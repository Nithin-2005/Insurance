import type {
  AiMetrics,
  ChatResponse,
  Claim,
  EvalRun,
  Invoice,
  Member,
  Payment,
  Policy,
  PolicyType,
  Profile,
  RecommendResponse,
  TokenResponse,
} from "../types";
import { baseApi } from "./baseApi";

/** One RTK Query slice per microservice, all routed through APIM (/api/<service>/...). */
export const api = baseApi.injectEndpoints({
  endpoints: (b) => ({
    // ---------------- user-service
    login: b.mutation<TokenResponse, { email: string; password: string; otp?: string }>({
      query: (body) => ({ url: "/users/login", method: "POST", body }),
    }),
    register: b.mutation<Profile, { email: string; password: string; full_name: string; phone?: string }>({
      query: (body) => ({ url: "/users/register", method: "POST", body }),
    }),
    forgotPassword: b.mutation<{ message: string }, { email: string }>({
      query: (body) => ({ url: "/users/password/forgot", method: "POST", body }),
    }),
    profile: b.query<Profile, void>({ query: () => "/users/profile", providesTags: ["Profile"] }),
    updateProfile: b.mutation<Profile, Partial<Profile> & { annual_income?: number }>({
      query: (body) => ({ url: "/users/profile", method: "PUT", body }),
      invalidatesTags: ["Profile", "AI"],
    }),
    submitKyc: b.mutation<{ status: string }, { doc_type: string; doc_number: string }>({
      query: (body) => ({ url: "/users/verify-kyc", method: "POST", body }),
      invalidatesTags: ["Profile"],
    }),
    adminUsers: b.query<Profile[], { q?: string; status_?: string }>({
      query: (params) => ({ url: "/users/admin/users", params }),
      providesTags: ["User"],
    }),
    pendingKyc: b.query<{ id: string; doc_type: string; doc_number_last4: string; auto_check_score: number }[], void>({
      query: () => "/users/admin/kyc",
      providesTags: ["Kyc"],
    }),
    decideKyc: b.mutation<unknown, { id: string; approve: boolean; reason?: string }>({
      query: ({ id, ...body }) => ({ url: `/users/admin/kyc/${id}/decision`, method: "POST", body }),
      invalidatesTags: ["Kyc", "User"],
    }),
    setUserStatus: b.mutation<Profile, { id: string; status: string; reason: string }>({
      query: ({ id, ...body }) => ({ url: `/users/admin/users/${id}/status`, method: "PUT", body }),
      invalidatesTags: ["User"],
    }),
    userStats: b.query<{ total_customers: number; pending_kyc: number; by_status: Record<string, number> }, void>({
      query: () => "/users/admin/stats",
    }),

    // ---------------- policy-service
    policyTypes: b.query<PolicyType[], void>({ query: () => "/policies/policy-types", providesTags: ["PolicyType"] }),
    comparePolicies: b.query<PolicyType[], string[]>({
      query: (codes) => `/policies/compare?${codes.map((c) => `codes=${encodeURIComponent(c)}`).join("&")}`,
    }),
    quote: b.mutation<{ annual_premium: string; instalment: string }, Record<string, unknown>>({
      query: (body) => ({ url: "/policies/quote", method: "POST", body }),
    }),
    myPolicies: b.query<Policy[], void>({ query: () => "/policies/policies", providesTags: ["Policy"] }),
    policy: b.query<Policy, string>({ query: (id) => `/policies/policy/${id}`, providesTags: ["Policy"] }),
    buyPolicy: b.mutation<Policy, { policy_type_code: string; sum_insured: string; premium_frequency: string; age?: number; insured_members: Member[] }>({
      query: (body) => ({ url: "/policies/policies", method: "POST", body }),
      invalidatesTags: ["Policy", "Invoice", "AI"],
    }),
    renewPolicy: b.mutation<Policy, string>({
      query: (id) => ({ url: `/policies/renew/${id}`, method: "PUT" }),
      invalidatesTags: ["Policy", "Invoice"],
    }),
    cancelPolicy: b.mutation<{ refund_amount: string }, { id: string; reason: string }>({
      query: ({ id, reason }) => ({ url: `/policies/policy/${id}`, method: "DELETE", params: { reason } }),
      invalidatesTags: ["Policy", "Payment"],
    }),
    createPolicyType: b.mutation<PolicyType, Record<string, unknown>>({
      query: (body) => ({ url: "/policies/policy-types", method: "POST", body }),
      invalidatesTags: ["PolicyType"],
    }),
    updatePolicyType: b.mutation<PolicyType, { id: string } & Record<string, unknown>>({
      query: ({ id, ...body }) => ({ url: `/policies/policy-types/${id}`, method: "PUT", body }),
      invalidatesTags: ["PolicyType"],
    }),
    retirePolicyType: b.mutation<void, string>({
      query: (id) => ({ url: `/policies/policy-types/${id}`, method: "DELETE" }),
      invalidatesTags: ["PolicyType"],
    }),
    policyStats: b.query<{ total_policies: number; gross_written_premium: string; by_category: Record<string, number>; renewals_due_30d: number }, void>({
      query: () => "/policies/admin/stats",
    }),

    // ---------------- claims-service
    myClaims: b.query<Claim[], { status?: string; fraud_band?: string } | void>({
      query: (params) => ({ url: "/claims/claims", params: params ?? undefined }),
      providesTags: ["Claim"],
    }),
    claim: b.query<Claim, string>({ query: (id) => `/claims/claim/${id}`, providesTags: ["Claim"] }),
    fileClaim: b.mutation<Claim, { policy_id: string; claim_type: string; incident_date: string; description: string; amount_claimed: string }>({
      query: (body) => ({ url: "/claims/claim", method: "POST", body }),
      invalidatesTags: ["Claim", "AI"],
    }),
    uploadEvidence: b.mutation<unknown, { id: string; file: File; doc_type: string }>({
      query: ({ id, file, doc_type }) => {
        const form = new FormData();
        form.append("file", file);
        form.append("doc_type", doc_type);
        return { url: `/claims/claim/${id}/documents`, method: "POST", body: form };
      },
      invalidatesTags: ["Claim"],
    }),
    updateClaim: b.mutation<Claim, { id: string; action: string; reason?: string; amount_approved?: string }>({
      query: ({ id, ...body }) => ({ url: `/claims/claim/${id}`, method: "PUT", body }),
      invalidatesTags: ["Claim"],
    }),
    claimStats: b.query<{ total_claims: number; pending: number; by_status: Record<string, number>; by_fraud_band: Record<string, number>; approved_amount: string }, void>({
      query: () => "/claims/admin/stats",
    }),

    // ---------------- payment-service
    invoices: b.query<Invoice[], void>({ query: () => "/payments/invoices", providesTags: ["Invoice"] }),
    payments: b.query<Payment[], void>({ query: () => "/payments/payments", providesTags: ["Payment"] }),
    pay: b.mutation<Payment, { invoice_id: string; method: string; payment_token: string; idempotencyKey: string }>({
      query: ({ idempotencyKey, ...body }) => ({
        url: "/payments/payment",
        method: "POST",
        body,
        headers: { "Idempotency-Key": idempotencyKey },
      }),
      invalidatesTags: ["Invoice", "Payment", "Policy"],
    }),
    revenue: b.query<{ revenue_by_month: { month: string; charge: string; refund: string; payout: string }[]; total_revenue: string; overdue_invoices: number }, void>({
      query: () => "/payments/admin/stats",
    }),

    // ---------------- ai-service
    recommend: b.query<RecommendResponse, void>({
      query: () => ({ url: "/ai/recommend", method: "POST", body: {} }),
      providesTags: ["AI"],
    }),
    riskScore: b.query<RecommendResponse["risk"], void>({
      query: () => ({ url: "/ai/risk-score", method: "POST", body: {} }),
      providesTags: ["AI"],
    }),
    chat: b.mutation<ChatResponse, { message: string; conversation_id?: string }>({
      query: (body) => ({ url: "/ai/chat", method: "POST", body }),
    }),
    chatFeedback: b.mutation<void, { message_id: string; rating: 1 | -1 }>({
      query: ({ message_id, rating }) => ({ url: `/ai/chat/${message_id}/feedback`, method: "POST", params: { rating } }),
    }),
    aiMetrics: b.query<AiMetrics, void>({ query: () => "/ai/admin/ai-metrics" }),
    evalRuns: b.query<EvalRun[], void>({ query: () => "/ai/admin/eval-runs" }),
  }),
});

export const {
  useLoginMutation, useRegisterMutation, useForgotPasswordMutation, useProfileQuery, useUpdateProfileMutation,
  useSubmitKycMutation, useAdminUsersQuery, usePendingKycQuery, useDecideKycMutation, useSetUserStatusMutation,
  useUserStatsQuery, usePolicyTypesQuery, useComparePoliciesQuery, useQuoteMutation, useMyPoliciesQuery,
  usePolicyQuery, useBuyPolicyMutation, useRenewPolicyMutation, useCancelPolicyMutation,
  useCreatePolicyTypeMutation, useUpdatePolicyTypeMutation, useRetirePolicyTypeMutation, usePolicyStatsQuery,
  useMyClaimsQuery, useClaimQuery, useFileClaimMutation, useUploadEvidenceMutation, useUpdateClaimMutation,
  useClaimStatsQuery, useInvoicesQuery, usePaymentsQuery, usePayMutation, useRevenueQuery, useRecommendQuery,
  useRiskScoreQuery, useChatMutation, useChatFeedbackMutation, useAiMetricsQuery, useEvalRunsQuery,
} = api;
