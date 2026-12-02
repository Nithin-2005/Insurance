// =====================================================================================
// InsureFlow AI — Azure landing zone (single region, zone-redundant)
//   az deployment group create -g rg-insureflow-prod -f infra/bicep/main.bicep -p env=prod
// =====================================================================================
targetScope = 'resourceGroup'

@allowed(['dev', 'prod'])
param env string = 'prod'
param location string = resourceGroup().location
param aksAdminGroupObjectId string
param apimPublisherEmail string = 'platform@insureflow.ai'

var prefix = 'insureflow-${env}'
var compact = 'insureflow${env}'
var isProd = env == 'prod'
var tags = { workload: 'insureflow-ai', env: env, costCenter: 'digital-insurance', dataClass: 'confidential' }
var topics = ['user-events', 'policy-events', 'claim-events', 'payment-events']
// topic -> subscribing services (one subscription per consumer service)
var subscriptions = [
  { topic: 'user-events', sub: 'notification-service' }
  { topic: 'policy-events', sub: 'payment-service' }
  { topic: 'policy-events', sub: 'notification-service' }
  { topic: 'claim-events', sub: 'payment-service' }
  { topic: 'claim-events', sub: 'policy-service' }
  { topic: 'claim-events', sub: 'notification-service' }
  { topic: 'payment-events', sub: 'policy-service' }
  { topic: 'payment-events', sub: 'claims-service' }
  { topic: 'payment-events', sub: 'notification-service' }
]
var services = ['user-service', 'policy-service', 'claims-service', 'payment-service', 'notification-service', 'ai-service']

// ---------------------------------------------------------------- observability
resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${prefix}'
  location: location
  tags: tags
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: isProd ? 90 : 30 }
}

resource appi 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${prefix}'
  location: location
  kind: 'web'
  tags: tags
  properties: { Application_Type: 'web', WorkspaceResourceId: law.id, DisableLocalAuth: true }
}

// ---------------------------------------------------------------- network
resource vnet 'Microsoft.Network/virtualNetworks@2024-01-01' = {
  name: 'vnet-${prefix}'
  location: location
  tags: tags
  properties: {
    addressSpace: { addressPrefixes: ['10.20.0.0/16'] }
    subnets: [
      { name: 'snet-aks', properties: { addressPrefix: '10.20.0.0/20' } }
      { name: 'snet-apim', properties: { addressPrefix: '10.20.16.0/24' } }
      { name: 'snet-private-endpoints', properties: { addressPrefix: '10.20.17.0/24' } }
      {
        name: 'snet-postgres'
        properties: {
          addressPrefix: '10.20.18.0/24'
          delegations: [{ name: 'pg', properties: { serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers' } }]
        }
      }
    ]
  }
}

// ---------------------------------------------------------------- identity & secrets
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'kv-${compact}'
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'premium' }          // HSM-backed keys for CMK + JWT signing key
    enableRbacAuthorization: true
    enablePurgeProtection: true
    softDeleteRetentionInDays: 90
    publicNetworkAccess: 'Disabled'
    networkAcls: { defaultAction: 'Deny', bypass: 'AzureServices' }
  }
}

resource workloadIds 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = [for s in services: {
  name: 'id-${s}-${env}'
  location: location
  tags: tags
}]

// ---------------------------------------------------------------- container platform
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'acr${compact}'
  location: location
  tags: tags
  sku: { name: 'Premium' }
  properties: {
    adminUserEnabled: false
    publicNetworkAccess: 'Disabled'
    policies: { trustPolicy: { status: 'enabled', type: 'Notary' }, retentionPolicy: { status: 'enabled', days: 30 } }
  }
}

resource aks 'Microsoft.ContainerService/managedClusters@2024-05-01' = {
  name: 'aks-${prefix}'
  location: location
  tags: tags
  identity: { type: 'SystemAssigned' }
  sku: { name: 'Base', tier: isProd ? 'Standard' : 'Free' }   // Standard = uptime SLA
  properties: {
    kubernetesVersion: '1.30'
    dnsPrefix: prefix
    enableRBAC: true
    disableLocalAccounts: true
    aadProfile: { managed: true, enableAzureRBAC: true, adminGroupObjectIDs: [aksAdminGroupObjectId] }
    apiServerAccessProfile: { enablePrivateCluster: isProd }
    oidcIssuerProfile: { enabled: true }
    securityProfile: {
      workloadIdentity: { enabled: true }
      defender: { logAnalyticsWorkspaceResourceId: law.id, securityMonitoring: { enabled: true } }
      imageCleaner: { enabled: true, intervalHours: 48 }
    }
    networkProfile: { networkPlugin: 'azure', networkPluginMode: 'overlay', networkPolicy: 'cilium', networkDataplane: 'cilium' }
    autoUpgradeProfile: { upgradeChannel: 'patch', nodeOSUpgradeChannel: 'NodeImage' }
    addonProfiles: {
      azureKeyvaultSecretsProvider: { enabled: true, config: { enableSecretRotation: 'true', rotationPollInterval: '2m' } }
      omsagent: { enabled: true, config: { logAnalyticsWorkspaceResourceID: law.id } }
      azurepolicy: { enabled: true }
    }
    agentPoolProfiles: [
      {
        name: 'system'
        mode: 'System'
        vmSize: 'Standard_D4ds_v5'
        count: isProd ? 3 : 1
        availabilityZones: isProd ? ['1', '2', '3'] : []
        vnetSubnetID: vnet.properties.subnets[0].id
        osSKU: 'AzureLinux'
        nodeTaints: ['CriticalAddonsOnly=true:NoSchedule']
      }
      {
        name: 'apps'
        mode: 'User'
        vmSize: 'Standard_D8ds_v5'
        enableAutoScaling: true
        minCount: isProd ? 3 : 1
        maxCount: isProd ? 12 : 3
        availabilityZones: isProd ? ['1', '2', '3'] : []
        vnetSubnetID: vnet.properties.subnets[0].id
        osSKU: 'AzureLinux'
      }
    ]
  }
}

// AKS kubelet pulls from ACR (AcrPull)
resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, aks.id, 'acrpull')
  scope: acr
  properties: {
    principalId: aks.properties.identityProfile.kubeletidentity.objectId
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
    principalType: 'ServicePrincipal'
  }
}

// Federated credentials: K8s service account <-> managed identity (no secrets in pods)
resource fic 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = [for (s, i) in services: {
  parent: workloadIds[i]
  name: 'fic-${s}'
  properties: {
    issuer: aks.properties.oidcIssuerProfile.issuerURL
    subject: 'system:serviceaccount:insureflow:${s}'
    audiences: ['api://AzureADTokenExchange']
  }
}]

// ---------------------------------------------------------------- data
resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2023-12-01-preview' = {
  name: 'psql-${prefix}'
  location: location
  tags: tags
  sku: { name: isProd ? 'Standard_D4ds_v5' : 'Standard_B2ms', tier: isProd ? 'GeneralPurpose' : 'Burstable' }
  properties: {
    version: '16'
    storage: { storageSizeGB: 256, autoGrow: 'Enabled' }
    backup: { backupRetentionDays: 35, geoRedundantBackup: isProd ? 'Enabled' : 'Disabled' }
    highAvailability: { mode: isProd ? 'ZoneRedundant' : 'Disabled' }
    network: { delegatedSubnetResourceId: vnet.properties.subnets[3].id, publicNetworkAccess: 'Disabled' }
    authConfig: { activeDirectoryAuth: 'Enabled', passwordAuth: 'Disabled', tenantId: subscription().tenantId }
  }
}

resource dbs 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2023-12-01-preview' = [for d in ['users_db', 'policies_db', 'claims_db', 'payments_db', 'notifications_db', 'ai_db']: {
  parent: pg
  name: d
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
}]

resource pgTls 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2023-12-01-preview' = {
  parent: pg
  name: 'require_secure_transport'
  properties: { value: 'on', source: 'user-override' }
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'st${compact}'
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: { name: isProd ? 'Standard_ZRS' : 'Standard_LRS' }
  properties: {
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false            // Entra ID only; SAS = user-delegation SAS
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    publicNetworkAccess: 'Disabled'
    encryption: { requireInfrastructureEncryption: true, services: { blob: { enabled: true } }, keySource: 'Microsoft.Storage' }
  }
}

resource blobSvc 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    isVersioningEnabled: true
    deleteRetentionPolicy: { enabled: true, days: 30 }
    containerDeleteRetentionPolicy: { enabled: true, days: 30 }
  }
}

resource containers 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = [for c in ['claim-evidence', 'kyc', 'invoices']: {
  parent: blobSvc
  name: c
  properties: { publicAccess: 'None' }
}]

// ---------------------------------------------------------------- messaging
resource sb 'Microsoft.ServiceBus/namespaces@2022-10-01-preview' = {
  name: 'sb-${prefix}'
  location: location
  tags: tags
  sku: { name: 'Premium', tier: 'Premium', capacity: 1 }   // VNet + zone redundancy
  properties: { disableLocalAuth: true, publicNetworkAccess: 'Disabled', minimumTlsVersion: '1.2' }
}

resource sbTopics 'Microsoft.ServiceBus/namespaces/topics@2022-10-01-preview' = [for t in topics: {
  parent: sb
  name: t
  properties: { requiresDuplicateDetection: true, duplicateDetectionHistoryTimeWindow: 'PT10M', defaultMessageTimeToLive: 'P14D' }
}]

resource sbSubs 'Microsoft.ServiceBus/namespaces/topics/subscriptions@2022-10-01-preview' = [for s in subscriptions: {
  name: '${sb.name}/${s.topic}/${s.sub}'
  properties: { maxDeliveryCount: 10, deadLetteringOnMessageExpiration: true, lockDuration: 'PT1M' }
  dependsOn: [sbTopics]
}]

// ---------------------------------------------------------------- AI
resource aoai 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: 'aoai-${prefix}'
  location: location
  tags: tags
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: { customSubDomainName: 'aoai-${prefix}', publicNetworkAccess: 'Disabled', disableLocalAuth: true }
}

resource gpt 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: aoai
  name: 'gpt-4o'
  sku: { name: 'GlobalStandard', capacity: 150 }
  properties: { model: { format: 'OpenAI', name: 'gpt-4o', version: '2024-08-06' }, raiPolicyName: 'Microsoft.DefaultV2' }
}

resource embed 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: aoai
  name: 'text-embedding-3-large'
  sku: { name: 'Standard', capacity: 120 }
  properties: { model: { format: 'OpenAI', name: 'text-embedding-3-large', version: '1' } }
  dependsOn: [gpt]
}

resource search 'Microsoft.Search/searchServices@2024-06-01-preview' = {
  name: 'srch-${prefix}'
  location: location
  tags: tags
  sku: { name: 'standard' }
  properties: {
    replicaCount: isProd ? 2 : 1           // 2+ replicas = read SLA
    partitionCount: 1
    semanticSearch: 'standard'
    publicNetworkAccess: 'disabled'
    disableLocalAuth: true
  }
}

resource contentSafety 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: 'cs-${prefix}'
  location: location
  tags: tags
  kind: 'ContentSafety'
  sku: { name: 'S0' }
  properties: { customSubDomainName: 'cs-${prefix}', publicNetworkAccess: 'Disabled', disableLocalAuth: true }
}

// ---------------------------------------------------------------- edge
resource apim 'Microsoft.ApiManagement/service@2023-09-01-preview' = {
  name: 'apim-${prefix}'
  location: location
  tags: tags
  sku: { name: isProd ? 'Premium' : 'Developer', capacity: 1 }
  properties: {
    publisherEmail: apimPublisherEmail
    publisherName: 'InsureFlow AI'
    virtualNetworkType: 'External'
    virtualNetworkConfiguration: { subnetResourceId: vnet.properties.subnets[1].id }
  }
  identity: { type: 'SystemAssigned' }
}

// ---------------------------------------------------------------- RBAC for workload identities (least privilege)
var roles = {
  sbSender: '69a216fc-b8fb-44d8-bc22-1f3c2cd27a39'
  sbReceiver: '4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0'
  blobContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  kvSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
  aoaiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  searchReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
}

resource sbSend 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (s, i) in services: {
  name: guid(sb.id, s, 'send')
  scope: sb
  properties: { principalId: workloadIds[i].properties.principalId, principalType: 'ServicePrincipal',
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.sbSender) }
}]

resource sbRecv 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (s, i) in services: {
  name: guid(sb.id, s, 'recv')
  scope: sb
  properties: { principalId: workloadIds[i].properties.principalId, principalType: 'ServicePrincipal',
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.sbReceiver) }
}]

resource kvRead 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (s, i) in services: {
  name: guid(kv.id, s, 'kv')
  scope: kv
  properties: { principalId: workloadIds[i].properties.principalId, principalType: 'ServicePrincipal',
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsUser) }
}]

resource blobRw 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for i in [0, 2]: {   // user (KYC) + claims (evidence)
  name: guid(storage.id, services[i], 'blob')
  scope: storage
  properties: { principalId: workloadIds[i].properties.principalId, principalType: 'ServicePrincipal',
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.blobContributor) }
}]

resource aiOpenAI 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(aoai.id, 'ai-service')
  scope: aoai
  properties: { principalId: workloadIds[5].properties.principalId, principalType: 'ServicePrincipal',
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.aoaiUser) }
}

resource aiSearch 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(search.id, 'ai-service')
  scope: search
  properties: { principalId: workloadIds[5].properties.principalId, principalType: 'ServicePrincipal',
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchReader) }
}

// Private endpoints for every PaaS dependency (pattern shown for Key Vault; repeated per resource in modules/)
resource peKv 'Microsoft.Network/privateEndpoints@2024-01-01' = {
  name: 'pe-kv-${prefix}'
  location: location
  properties: {
    subnet: { id: vnet.properties.subnets[2].id }
    privateLinkServiceConnections: [{ name: 'kv', properties: { privateLinkServiceId: kv.id, groupIds: ['vault'] } }]
  }
}

output aksName string = aks.name
output acrLoginServer string = acr.properties.loginServer
output oidcIssuer string = aks.properties.oidcIssuerProfile.issuerURL
output workloadIdentityClientIds array = [for (s, i) in services: { service: s, clientId: workloadIds[i].properties.clientId }]
