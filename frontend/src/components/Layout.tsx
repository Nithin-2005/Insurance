import AdminPanelSettings from "@mui/icons-material/AdminPanelSettings";
import Assessment from "@mui/icons-material/Assessment";
import Dashboard from "@mui/icons-material/Dashboard";
import Description from "@mui/icons-material/Description";
import Gavel from "@mui/icons-material/Gavel";
import Logout from "@mui/icons-material/Logout";
import MenuIcon from "@mui/icons-material/Menu";
import Payments from "@mui/icons-material/Payments";
import People from "@mui/icons-material/People";
import Policy from "@mui/icons-material/Policy";
import Psychology from "@mui/icons-material/Psychology";
import ReceiptLong from "@mui/icons-material/ReceiptLong";
import SmartToy from "@mui/icons-material/SmartToy";
import {
  AppBar, Box, Divider, Drawer, IconButton, List, ListItemButton, ListItemIcon, ListItemText, ListSubheader,
  Toolbar, Tooltip, Typography, useMediaQuery, useTheme,
} from "@mui/material";
import { useState, type ReactNode } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { baseApi } from "../api/baseApi";
import { useAppDispatch, useAppSelector } from "../app/store";
import { isStaff, loggedOut } from "../features/auth/authSlice";

const W = 248;
type Item = { to: string; label: string; icon: ReactNode };

const customerNav: Item[] = [
  { to: "/", label: "Dashboard", icon: <Dashboard /> },
  { to: "/policies", label: "Policies", icon: <Policy /> },
  { to: "/claims", label: "Claims", icon: <Description /> },
  { to: "/payments", label: "Payments", icon: <Payments /> },
  { to: "/assistant", label: "AI Assistant", icon: <SmartToy /> },
];
const adminNav: Item[] = [
  { to: "/admin", label: "Admin Dashboard", icon: <AdminPanelSettings /> },
  { to: "/admin/users", label: "User Management", icon: <People /> },
  { to: "/admin/policies", label: "Policy Management", icon: <ReceiptLong /> },
  { to: "/admin/claims", label: "Claims Management", icon: <Gavel /> },
  { to: "/admin/reports", label: "Reporting", icon: <Assessment /> },
  { to: "/admin/ai", label: "AI Monitoring", icon: <Psychology /> },
];

export default function Layout() {
  const roles = useAppSelector((s) => s.auth.roles);
  const dispatch = useAppDispatch();
  const nav = useNavigate();
  const t = useTheme();
  const mobile = useMediaQuery(t.breakpoints.down("md"));
  const [open, setOpen] = useState(false);
  const staff = isStaff(roles);

  const items = (list: Item[]) =>
    list.map((i) => (
      <ListItemButton key={i.to} component={NavLink} to={i.to} end onClick={() => setOpen(false)}
        sx={{ borderRadius: 2, mx: 1, "&.active": { bgcolor: "primary.main", color: "#fff", "& svg": { color: "#fff" } } }}>
        <ListItemIcon sx={{ minWidth: 36 }}>{i.icon}</ListItemIcon>
        <ListItemText primary={i.label} />
      </ListItemButton>
    ));

  const drawer = (
    <Box>
      <Toolbar><Typography variant="h6" color="primary">InsureFlow <b>AI</b></Typography></Toolbar>
      <Divider />
      {!staff && <List>{items(customerNav)}</List>}
      {staff && <List subheader={<ListSubheader>Administration</ListSubheader>}>{items(adminNav)}</List>}
    </Box>
  );

  return (
    <Box display="flex">
      <AppBar position="fixed" color="inherit" elevation={0}
        sx={{ borderBottom: "1px solid #E3E8F0", width: { md: `calc(100% - ${W}px)` }, ml: { md: `${W}px` } }}>
        <Toolbar>
          {mobile && <IconButton onClick={() => setOpen(true)} aria-label="open navigation"><MenuIcon /></IconButton>}
          <Box flex={1} />
          <Tooltip title="Sign out">
            <IconButton aria-label="sign out" onClick={() => { dispatch(loggedOut()); dispatch(baseApi.util.resetApiState()); nav("/login"); }}>
              <Logout />
            </IconButton>
          </Tooltip>
        </Toolbar>
      </AppBar>
      <Drawer variant={mobile ? "temporary" : "permanent"} open={mobile ? open : true} onClose={() => setOpen(false)}
        sx={{ width: W, "& .MuiDrawer-paper": { width: W, boxSizing: "border-box" } }}>
        {drawer}
      </Drawer>
      <Box component="main" flex={1} p={{ xs: 2, md: 4 }} mt={8} minWidth={0}>
        <Outlet />
      </Box>
    </Box>
  );
}
