import React, { useEffect, useRef, useState } from "react";
import { Activity, AlertCircle, Bell, Bot, ClipboardList, Check, CheckCircle2, Clock3, CloudUpload, ExternalLink, FileImage, FileSpreadsheet, Filter, Hash, Inbox, LayoutDashboard, ListChecks, LoaderCircle, LogOut, MessageCircle, MessageSquare, Plus, RefreshCw, Search, Settings, ShoppingBag, Users, Workflow, X, Smartphone, HardDriveUpload, Menu, Moon, Sun, Trash2, } from "lucide-react";
import { api, apiDate, fmtDate, shortDate } from "./lib/api";
import type { Account, Activity as ActivityItem, CAM, Group, LeadIntake, OutboxItem, Overview, Shop, Task, TaskCreatePayload } from "./types";
import StatusBadge from "./components/StatusBadge";
type Page = "overview" | "lead-intake" | "tasks" | "s2s" | "accounts" | "teams" | "groups" | "shops" | "automation" | "auto-replies" | "logs" | "settings";
const localDateTimeValue = (value: string | Date) => { const date = value instanceof Date ? value : apiDate(value); return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
const NAV = [
    {
        label: "WORKSPACE", items: [
            { id: "overview", label: "Tổng quan", icon: LayoutDashboard },
            { id: "lead-intake", label: "Tiếp nhận Leadẻ", icon: ClipboardList, count: "leads" },
            { id: "tasks", label: "Quản lý nhiệm vụ", icon: ListChecks },
            { id: "s2s", label: "Nhiệm vụ S2S", icon: FileSpreadsheet },
        ]
    },
    {
        label: "TỔ CHỨC", items: [
            { id: "accounts", label: "Tài khoản Zalo", icon: MessageCircle },
            { id: "teams", label: "Quản lý KAM", icon: Users },
            { id: "groups", label: "Nhóm Zalo", icon: Hash },
            { id: "shops", label: "Danh sách shop", icon: ShoppingBag },
        ]
    },
    {
        label: "VẬN HÀNH", items: [
            { id: "automation", label: "Automation & Queue", icon: Workflow, count: "outbox" },
            { id: "auto-replies", label: "Bot phản hồi seller", icon: Bot },
            { id: "logs", label: "Nhật ký hoạt động", icon: Activity },
        ]
    },
    { label: "HỆ THỐNG", items: [{ id: "settings", label: "Cài đặt tích hợp", icon: Settings }] },
] as const;
const PAGE_TITLE: Record<Page, {
    title: string;
    subtitle?: string;
}> = {
    overview: { title: "Tổng quan" },
    "lead-intake": { title: "Tiếp nhận yêu cầu Lead" },
    tasks: { title: "Quản lý nhiệm vụ" },
    s2s: { title: "Nhiệm vụ S2S", subtitle: "Đọc Sheet S2S, lọc SKU Uncompetitive và nhắn shop chỉnh giá theo deadline." },
    accounts: { title: "Tài khoản Zalo" },
    teams: { title: "Đội ngũ KAM" },
    groups: { title: "Nhóm Zalo" },
    shops: { title: "Danh sách shop" },
    automation: {title: "Automation & Outbox"},
    logs: {title: "Nhật ký hoạt động"},
    "auto-replies": {
        title: "Bot phản hồi seller",
        subtitle: "Thiết lập câu trả lời mẫu và nhóm Zalo được phép tự động phản hồi.",
    },
    settings: {
        title: "Cài đặt tích hợp"
    },
};
function App() {
    const [page, setPage] = useState<Page>(() => {
        try {
            const saved = window.localStorage.getItem("zalo-ops-page");
            const validPages: Page[] = ["overview", "lead-intake", "tasks", "s2s", "accounts", "teams", "groups", "shops", "automation", "auto-replies", "logs", "settings"];
            return validPages.includes(saved as Page) ? saved as Page : "overview";
        } catch { return "overview"; }
    });
    const [overview, setOverview] = useState<Overview | null>(null);
    const [tasks, setTasks] = useState<Task[]>([]);
    const [accounts, setAccounts] = useState<Account[]>([]);
    const [cams, setCams] = useState<CAM[]>([]);
    const [groups, setGroups] = useState<Group[]>([]);
    const [shops, setShops] = useState<Shop[]>([]);
    const [leadIntakes, setLeadIntakes] = useState<LeadIntake[]>([]);
    const [outbox, setOutbox] = useState<OutboxItem[]>([]);
    const [logs, setLogs] = useState<ActivityItem[]>([]);
    const [settings, setSettings] = useState<any>(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [toast, setToast] = useState<{
        type: "success" | "error" | "info";
        message: string;
    } | null>(null);
    const [mobileNav, setMobileNav] = useState(false);
    const [notificationsOpen, setNotificationsOpen] = useState(false);
    const [theme, setTheme] = useState<"light" | "dark">(() => {
        try {
            return window.localStorage.getItem("zalo-ops-theme") === "dark" ? "dark" : "light";
        }
        catch {
            return "light";
        }
    });
    const notify = (message: string, type: "success" | "error" | "info" = "success") => {
        setToast({ message, type });
        window.setTimeout(() => setToast(null), 4200);
    };
    const refresh = async (quiet = false) => {
        if (!quiet)
            setRefreshing(true);
        try {
            const requests = await Promise.allSettled([
                api.get("/overview"), api.get("/tasks"), api.get("/accounts"), api.get("/cams"), api.get("/groups"),
                api.get("/shops"), api.get("/lead-intake"), api.get("/outbox"), api.get("/logs"), api.get("/settings"),
            ]);
            // Inactive groups (e.g. personal groups pulled in by a sync) stay out of every list and picker.
            const setters: Array<(value: any) => void> = [setOverview, setTasks, setAccounts, setCams, (rows: Group[]) => setGroups(rows.filter(g => g.is_active)), setShops, setLeadIntakes, setOutbox, setLogs, setSettings];
            requests.forEach((result, index) => { if (result.status === "fulfilled")
                setters[index](result.value.data); });
            const firstError = requests.find((x) => x.status === "rejected") as PromiseRejectedResult | undefined;
            if (firstError && !quiet)
                notify(firstError.reason?.message || "Một số dữ liệu chưa tải được", "error");
        }
        catch (error) {
            if (!quiet)
                notify((error as Error).message, "error");
        }
        finally {
            setLoading(false);
            setRefreshing(false);
        }
    };
    useEffect(() => {
        try { window.localStorage.setItem("zalo-ops-page", page); }
        catch { /* storage may be unavailable */ }
    }, [page]);
    useEffect(() => {
        document.documentElement.classList.toggle("dark", theme === "dark");
        try {
            window.localStorage.setItem("zalo-ops-theme", theme);
        }
        catch { /* storage may be unavailable */ }
    }, [theme]);
    useEffect(() => {
        void refresh();
        const interval = window.setInterval(() => { void refresh(true); }, 12000);
        return () => window.clearInterval(interval);
    }, []);
    const activePage = PAGE_TITLE[page];
    const pendingOutbox = outbox.filter((x) => ["pending", "approved", "unknown"].includes(x.state)).length;
    const pendingLeads = leadIntakes.filter((x) => x.status === "pending").length;
    return (<div className="app-shell min-h-screen">
      <Sidebar page={page} setPage={setPage} pendingOutbox={pendingOutbox} pendingLeads={pendingLeads} mobileOpen={mobileNav} closeMobile={() => setMobileNav(false)}/>
      <div className="min-h-screen md:pl-[256px]">
        <header className="app-header sticky top-0 z-20 flex h-[70px] items-center gap-3 border-b border-slate-200 bg-white/95 px-4 backdrop-blur md:gap-4 md:px-8">
          <button className="btn-ghost md:hidden" onClick={() => setMobileNav(true)}>
            <Menu size={19}/>
          </button>
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-[17px] font-bold tracking-tight text-slate-900">{activePage.title}</h1>
            {activePage.subtitle && <p className="hidden text-xs text-slate-500 sm:block">{activePage.subtitle}</p>}
          </div>
          <div className="top-search hidden w-64 items-center rounded-lg border px-3 py-2 lg:flex">
            <input className="w-full bg-transparent pr-2 text-xs outline-none placeholder:text-slate-400" placeholder="Tìm nhiệm vụ, shop, nhóm Zalo..."/>
            <Search size={16} className="shrink-0 text-slate-400" aria-hidden="true"/>
          </div>
          <button onClick={() => setTheme((current) => current === "light" ? "dark" : "light")} className="btn-secondary theme-toggle !px-3 !py-2" title={theme === "light" ? "Chuyển sang giao diện tối" : "Chuyển sang giao diện sáng"} aria-label={theme === "light" ? "Chuyển sang giao diện tối" : "Chuyển sang giao diện sáng"}>{theme === "light" ? <Moon size={16}/> : <Sun size={16}/>}<span className="hidden text-xs sm:inline">{theme === "light" ? "Giao diện tối" : "Giao diện sáng"}</span>
          </button>
          <button onClick={() => void refresh()} className="btn-ghost !px-2.5" title="Làm mới">
            <RefreshCw size={16} className={refreshing ? "animate-spin" : ""}/>
          </button>
          <div className="relative">
            <button onClick={() => setNotificationsOpen((open) => !open)} className="relative btn-ghost !px-2.5" title="Thông báo" aria-expanded={notificationsOpen}>
              <Bell size={17}/>{(pendingOutbox + pendingLeads) > 0 && <span className="absolute right-1 top-1 h-2 w-2 rounded-full bg-rose-500 ring-2 ring-white"/>}
            </button>
            {notificationsOpen && <NotificationPopover pendingOutbox={pendingOutbox} pendingLeads={pendingLeads} tasks={tasks} logs={logs} setPage={(next) => { setPage(next); setNotificationsOpen(false); }} onClose={() => setNotificationsOpen(false)}/>}
          </div>
          <div className="hidden h-8 w-px bg-slate-200 sm:block"/>
          <div className="flex items-center gap-2">
            <div className="grid h-8 w-8 place-items-center rounded-full bg-zinc-900 text-xs font-bold text-white">AD</div>
            <div className="hidden leading-tight sm:block">
              <div className="text-xs font-semibold text-slate-800">admin</div>
            </div>
          </div>
        </header>

        <main className="mx-auto max-w-[1600px] p-4 md:p-7">
          {loading ? <div className="flex min-h-[55vh] items-center justify-center text-sm text-slate-500">
            <LoaderCircle className="mr-2 animate-spin" size={18}/>Đang tải dữ liệu vận hành...</div> : (<>
              {page === "overview" && <OverviewPage overview={overview} tasks={tasks} logs={logs} setPage={setPage}/>}
              {page === "lead-intake" && <LeadIntakePage intakes={leadIntakes} groups={groups} shops={shops} onRefresh={() => refresh(true)} notify={notify}/>}
              {page === "s2s" && <S2SPage groups={groups} onRefresh={() => refresh(true)} notify={notify} openTasks={() => setPage("tasks")}/>}
              {page === "tasks" && <TasksPage tasks={tasks} cams={cams} groups={groups} shops={shops} onRefresh={() => refresh(true)} notify={notify}/>}
              {page === "accounts" && <AccountsPage accounts={accounts} onRefresh={() => refresh(true)} notify={notify}/>}
              {page === "teams" && <TeamsPage cams={cams} accounts={accounts} onRefresh={() => refresh(true)} notify={notify}/>}
              {page === "groups" && <GroupsPage groups={groups} cams={cams} accounts={accounts} onRefresh={() => refresh(true)} notify={notify}/>}
              {page === "shops" && <ShopsPage shops={shops} groups={groups} cams={cams} onRefresh={() => refresh(true)} notify={notify}/>}
              {page === "automation" && <AutomationPage outbox={outbox} settings={settings} onRefresh={() => refresh(true)} notify={notify}/>}
              {page === "logs" && <LogsPage logs={logs}/>}
              {page === "auto-replies" && <AutoReplyPage groups={groups} notify={notify}/>}
              {page === "settings" && <SettingsPage settings={settings} onRefresh={() => refresh(true)} notify={notify}/>}
            </>)}
        </main>
      </div>
      {toast && <div className={`fixed bottom-5 right-5 z-[80] flex max-w-[420px] items-start gap-3 rounded-xl border px-4 py-3 shadow-xl ${toast.type === "error" ? "border-rose-200 bg-rose-50 text-rose-800" : toast.type === "info" ? "border-blue-200 bg-blue-50 text-blue-800" : "border-emerald-200 bg-emerald-50 text-emerald-800"}`}>
        <CheckCircle2 size={17} className="mt-0.5 shrink-0"/>
        <p className="text-sm">{toast.message}</p>
        <button onClick={() => setToast(null)}>
          <X size={15}/>
        </button>
      </div>}
    </div>);
}
function NotificationPopover({ pendingOutbox, pendingLeads, tasks, logs, setPage, onClose }: {
    pendingOutbox: number;
    pendingLeads: number;
    tasks: Task[];
    logs: ActivityItem[];
    setPage: (p: Page) => void;
    onClose: () => void;
}) {
    const overdue = tasks.filter((task) => task.status === "overdue").length;
    const notifications = [
        ...(pendingLeads ? [{ title: `${pendingLeads} yêu cầu Lead đang chờ phân loại`, detail: "Mở danh sách tiếp nhận Leader", target: "lead-intake" as Page, count: pendingLeads }] : []),
        ...(pendingOutbox ? [{ title: `${pendingOutbox} tin nhắn đang chờ xử lý`, detail: "Kiểm tra hàng đợi gửi tin nhắn", target: "automation" as Page, count: pendingOutbox }] : []),
        ...(overdue ? [{ title: `${overdue} nhiệm vụ đã quá hạn`, detail: "Xem các nhiệm vụ cần theo dõi", target: "tasks" as Page, count: overdue }] : []),
        ...logs.filter((item) => item.level === "error").slice(0, 2).map((item) => ({ title: item.message, detail: fmtDate(item.created_at), target: "logs" as Page, count: 1 })),
    ];
    return <>
    <button aria-label="Đóng bảng thông báo" className="fixed inset-0 z-40 cursor-default" onClick={onClose}/>
    <div className="notification-popover absolute right-0 top-12 z-50 w-[min(380px,calc(100vw-24px))] overflow-hidden rounded-xl border shadow-xl">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div>
          <h3 className="text-sm font-bold text-slate-900">Thông báo</h3>
          <p className="mt-0.5 text-[10px] text-slate-500">Các mục cần bạn chú ý</p>
        </div>
        <button className="btn-ghost !px-2 !py-1" onClick={onClose}>
          <X size={15}/>
        </button>
      </div>
      <div className="max-h-[360px] overflow-y-auto">{notifications.length ? notifications.map((item, index) => <button key={`${item.target}-${index}`} onClick={() => setPage(item.target)} className="flex w-full items-start gap-3 border-b border-slate-100 px-4 py-3 text-left transition hover:bg-slate-50">
          <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-amber-50 text-amber-600">
            <Bell size={13}/>
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-xs font-semibold text-slate-800">{item.title}</span>
            <span className="mt-1 block text-[10px] text-slate-500">{item.detail}</span>
          </span>
          <span className="text-[10px] font-semibold text-slate-500">{item.count}</span>
        </button>) : <div className="px-4 py-10 text-center">
          <CheckCircle2 size={22} className="mx-auto mb-2 text-emerald-500"/>
          <p className="text-xs font-semibold text-slate-700">Không có thông báo cần xử lý</p>
          <p className="mt-1 text-[10px] text-slate-400">Mọi thứ đang ổn.</p>
        </div>}</div>
      <div className="flex justify-end bg-slate-50 px-4 py-2">
        <button className="text-[11px] font-semibold text-blue-600" onClick={() => setPage("logs")}>Xem nhật ký hoạt động</button>
      </div>
    </div>
  </>;
}
function Sidebar({ page, setPage, pendingOutbox, pendingLeads, mobileOpen, closeMobile }: {
    page: Page;
    setPage: (p: Page) => void;
    pendingOutbox: number;
    pendingLeads: number;
    mobileOpen: boolean;
    closeMobile: () => void;
}) {
    return <>
    {mobileOpen && <button aria-label="Đóng menu" className="fixed inset-0 z-30 bg-slate-950/50 md:hidden" onClick={closeMobile}/>}
    <aside className={`app-sidebar fixed inset-y-0 left-0 z-40 flex w-[256px] flex-col text-zinc-300 transition-transform md:translate-x-0 ${mobileOpen ? "translate-x-0" : "-translate-x-full"}`}>
      <div className="flex h-[70px] items-center gap-3 border-b border-zinc-200 px-5 dark:border-white/10">
        <div className="min-w-0">
          <div className="sidebar-title truncate text-[14px] font-bold tracking-wide">Zalo AutomatIons</div>
        </div>
        <button aria-label="Đóng menu" className="sidebar-close ml-auto md:hidden" onClick={closeMobile}>
          <X size={18}/>
        </button>
      </div>
      <nav className="flex-1 overflow-y-auto px-3 py-5">
        {NAV.map((group) => <div key={group.label} className="mb-6">
          <div className="mb-2 px-3 text-[9px] font-bold tracking-[0.18em] text-zinc-500">{group.label}</div>
          <div className="space-y-1">{group.items.map((item) => {
                const Icon = item.icon;
                const selected = page === item.id;
                const count = "count" in item ? item.count === "leads" ? pendingLeads : pendingOutbox : 0;
                return <button key={item.id} onClick={() => { setPage(item.id as Page); closeMobile(); }} className={`group sidebar-nav-item flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-[13px] transition ${selected ? "sidebar-nav-active" : "sidebar-nav-idle"}`}>
                <Icon size={16}/>
                <span className="flex-1">{item.label}</span>{count > 0 && <span className={`rounded-full px-2 py-0.5 text-[10px] ${selected ? "sidebar-count-active" : "sidebar-count-idle"}`}>{count}</span>}
              </button>;
            })}</div>
        </div>)}
      </nav>
      <div className="border-t border-zinc-200 p-4 dark:border-white/10">
        <div className="sidebar-footer-card flex items-center justify-between rounded-xl px-3 py-3 text-xs">
          <span className="text-zinc-400">Hàng đợi cần xử lý</span>
          <span className="sidebar-footer-count font-semibold">{pendingOutbox}</span>
        </div>
      </div>
    </aside>
  </>;
}
function SectionHeading({ title, subtitle, action }: {
    title: string;
    subtitle?: string;
    action?: React.ReactNode;
}) {
    return <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
    <div>
      <h2 className="text-base font-bold text-slate-900">{title}</h2>{subtitle && <p className="mt-1 text-xs text-slate-500">{subtitle}</p>}</div>{action}</div>;
}
function MetricCard({ label, value, delta, icon: Icon, tint, note }: {
    label: string;
    value: string | number;
    delta?: string;
    icon: any;
    tint: string;
    note?: string;
}) {
    return <div className="panel p-5">
    <div className="flex items-start justify-between">
      <div>
        <p className="text-xs font-medium text-slate-500">{label}</p>
        <p className="mt-2 text-[27px] font-bold tracking-tight text-slate-900">{value}</p>
      </div>
      <div className={`grid h-10 w-10 place-items-center rounded-xl ${tint}`}>
        <Icon size={19}/>
      </div>
    </div>
    <div className="mt-3 flex items-center gap-1.5 text-[11px] text-slate-500">{delta && <span className="font-semibold text-emerald-600">{delta}</span>}{note || "So với dữ liệu hiện tại"}</div>
  </div>;
}
function OverviewPage({ overview, tasks, logs, setPage }: {
    overview: Overview | null;
    tasks: Task[];
    logs: ActivityItem[];
    setPage: (p: Page) => void;
}) {
    const hour = new Date().getHours();
    const greeting = hour < 12 ? "Chào buổi sáng" : hour < 18 ? "Chào buổi chiều" : "Chào buổi tối";
    const followUpTasks = tasks.filter((task) => ["needs_check", "needs_review", "overdue"].includes(task.status));
    return <div className="space-y-6">
    <h2 className="text-xl font-bold text-slate-900">{greeting}, admin <span className="text-xl">👋</span>
    </h2>
    {/* Hàng trên: 3 thẻ KPI, mỗi thẻ chiếm 1/3 chiều rộng */}
    <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
      <MetricCard label="Tổng nhiệm vụ" value={overview?.tasks_total ?? 0} icon={ListChecks} tint="bg-blue-50 text-blue-600" delta={`${overview?.tasks_open ?? 0} đang mở`} note=" · chưa hoàn tất"/>
      <MetricCard label="Nhiệm vụ quá hạn" value={overview?.tasks_overdue ?? 0} icon={AlertCircle} tint="bg-rose-50 text-rose-600" delta="Cần chú ý" note=" · kiểm tra deadline"/>
      <MetricCard label="Đang chờ shop" value={overview?.tasks_waiting ?? 0} icon={Clock3} tint="bg-amber-50 text-amber-600" delta="Chờ phản hồi" note=" · theo dõi phản hồi"/>
    </div>

    {/* Hàng dưới: 2 thẻ chia đều chiều rộng */}
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <div className="min-w-0">
        <MetricCard label="Nhiệm vụ cần theo dõi" value={followUpTasks.length} icon={ClipboardList} tint="bg-violet-50 text-violet-600" delta="Cần KAM kiểm tra" note=" · xác minh hoặc quá hạn"/>
      </div>

      <div className="panel min-w-0 p-5">
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-sm font-bold text-slate-900">Hoạt động gần đây</h3>
          <button onClick={() => setPage("logs")} className="text-xs font-semibold text-blue-600">Xem tất cả</button>
        </div>
        <div className="grid gap-x-8 gap-y-4 md:grid-cols-2">{logs.slice(0, 8).map((item) => <div className="flex gap-3" key={item.id}>
            <div className={`mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full ${item.level === "warning" ? "bg-amber-50 text-amber-600" : item.level === "error" ? "bg-rose-50 text-rose-600" : "bg-blue-50 text-blue-600"}`}>
              <Activity size={13}/>
            </div>
            <div className="min-w-0">
              <p className="text-xs leading-5 text-slate-700">{item.message}</p>
              <p className="mt-1 text-[10px] text-slate-400">{fmtDate(item.created_at)}</p>
            </div>
          </div>)}</div>
        {logs.length === 0 && <p className="text-xs text-slate-400">Chưa có hoạt động.</p>}
      </div>
    </div>
  </div>;
}
function EmptyState({ title, description }: {
    title: string;
    description: string;
}) {
    return <div className="px-6 py-12 text-center">
    <div className="mx-auto mb-3 grid h-10 w-10 place-items-center rounded-xl bg-slate-100 text-slate-400">
      <Inbox size={18}/>
    </div>
    <p className="text-sm font-semibold text-slate-700">{title}</p>
    <p className="mt-1 text-xs text-slate-400">{description}</p>
  </div>;
}
function LeadIntakePage({ intakes, groups, shops, onRefresh, notify }: {
    intakes: LeadIntake[];
    groups: Group[];
    shops: Shop[];
    onRefresh: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
}) {
    const [activeId, setActiveId] = useState("");
    const [taskTypes, setTaskTypes] = useState<Array<{
        key: string;
        label: string;
    }>>([{ key: "general", label: "Công việc chung" }]);
    const [form, setForm] = useState({ title: "", task_type: "general", priority: "normal", shop_id: "", group_id: "", deadline: "" });
    const [busy, setBusy] = useState(false);
    useEffect(() => { api.get("/task-types").then(r => { if (Array.isArray(r.data) && r.data.length)
        setTaskTypes(r.data); }).catch(() => undefined); }, []);
    useEffect(() => { if (!activeId && intakes.length)
        setActiveId(intakes[0].id); if (activeId && !intakes.some(x => x.id === activeId))
        setActiveId(intakes[0]?.id || ""); }, [intakes, activeId]);
    const active = intakes.find(x => x.id === activeId);
    useEffect(() => {
        if (!active)
            return;
        const match = shops.find((shop) => active.suggested_shop_name &&
            shop.name.toLowerCase() ===
                active.suggested_shop_name.toLowerCase());
        setForm({
            title: active.suggested_title || "Yêu cầu mới từ Lead",
            task_type: active.suggested_task_type || "general",
            priority: active.suggested_priority || "normal",
            shop_id: match?.id || "",
            group_id: "",
            deadline: active.suggested_deadline ? localDateTimeValue(active.suggested_deadline) : "",
        });
    }, [active?.id]);
    const convert = async (event: React.FormEvent) => {
        event.preventDefault();
        if (!active)
            return;
        setBusy(true);
        try {
            await api.post(`/lead-intake/${active.id}/convert`, {
                title: form.title,
                task_type: form.task_type,
                priority: form.priority,
                description: active.content,
                shop_id: form.shop_id || null,
                group_id: null,
                deadline: form.deadline
                    ? new Date(form.deadline).toISOString()
                    : null,
            });
            notify("Đã chuyển Lead thành task và phân công theo nhóm KAM.");
            setActiveId("");
            onRefresh();
        }
        catch (error) {
            notify((error as Error).message, "error");
        }
        finally {
            setBusy(false);
        }
    };
    const dismiss = async () => { if (!active)
        return; setBusy(true); try {
        await api.post(`/lead-intake/${active.id}/dismiss`);
        notify("Đã bỏ qua yêu cầu Lead.", "info");
        setActiveId("");
        onRefresh();
    }
    catch (err) {
        notify((err as Error).message, "error");
    }
    finally {
        setBusy(false);
    } };
    const targetGroups = groups.filter(g => !g.is_lead_source && g.is_active && g.cam_id && g.account_id);
    return <div className="space-y-4">
    <SectionHeading title="Hàng chờ tiếp nhận Leadẻ" action={<button className="btn-secondary" onClick={onRefresh}>
        <RefreshCw size={14}/> Làm mới</button>}/>
    <div className="mb-2 rounded-lg border border-blue-100 bg-blue-50 px-4 py-3 text-xs leading-5 text-blue-800">Bước xử lý: nhận message → lọc nội dung và deadline → dò shop/chủ shop → tự định tuyến nhóm và KAM. Nếu không xác định được shop, hệ thống phân phối đến các KAM đang hoạt động; tin nhắn gửi shop vẫn phải qua hàng duyệt.</div>
    <div className="grid min-h-[560px] gap-4 xl:grid-cols-[360px_1fr]">
      <div className="panel overflow-hidden">
        <div className="border-b border-slate-100 px-4 py-3">
          <p className="text-sm font-bold text-slate-800">Yêu cầu đang chờ</p>
          <p className="mt-1 text-[10px] text-slate-400">{intakes.length} mục chưa xử lý</p>
        </div>
        <div className="max-h-[650px] overflow-y-auto">{intakes.map(item => <button key={item.id} onClick={() => setActiveId(item.id)} className={`w-full border-b border-slate-100 p-4 text-left transition ${activeId === item.id ? "bg-blue-50/70" : "hover:bg-slate-50"}`}>
            <div className="flex items-center justify-between gap-2">
              <span className="badge bg-amber-50 text-amber-700">Chờ phân loại</span>
              <span className="text-[10px] text-slate-400">{shortDate(item.created_at)}</span>
            </div>
            <p className="mt-2 line-clamp-2 text-xs font-semibold text-slate-800">{item.suggested_title}</p>
            <p className="mt-1 text-[10px] text-slate-500">{item.sender_name} · {item.group_name}</p>
            <p className="mt-2 line-clamp-2 text-[11px] leading-5 text-slate-500">{item.content}</p>
          </button>)}{intakes.length === 0 && <EmptyState title="Chưa có Lead mới" description="Đánh dấu một nhóm trong mục Nhóm Zalo là Nhóm Lead. Tin nhắn mới từ nhóm đó sẽ xuất hiện tại đây."/>}</div>
      </div>{active ? <div className="panel p-5">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Source message · {active.group_name}</p>
            <h3 className="mt-1 text-base font-bold text-slate-900">Phân loại và điều phối yêu cầu</h3>
            <p className="mt-1 text-xs text-slate-500">Người gửi: {active.sender_name} · {active.account_name} · {fmtDate(active.created_at)}</p>
          </div>
          <span className="badge bg-blue-50 text-blue-700">Gợi ý tự động · cần duyệt</span>
        </div>
        <div className="my-4 rounded-xl bg-slate-50 p-4">
          <p className="mb-2 text-[10px] font-bold uppercase tracking-wide text-slate-400">Nội dung tin nhắn gốc</p>
          <p className="whitespace-pre-wrap text-sm leading-6 text-slate-700">{active.content}</p>
        </div>
        <form onSubmit={convert} className="space-y-3">
          <div>
            <label className="form-label">Tên nhiệm vụ *</label>
            <input required className="field" value={form.title} onChange={e => setForm(f => ({ ...f, title: e.target.value }))}/>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="form-label">Loại nhiệm vụ</label>
              <select className="field" value={form.task_type} onChange={e => setForm(f => ({ ...f, task_type: e.target.value }))}>{taskTypes.map(t => <option key={t.key} value={t.key}>{t.label}</option>)}</select>
            </div>
            <div>
              <label className="form-label">Ưu tiên</label>
              <select className="field" value={form.priority} onChange={e => setForm(f => ({ ...f, priority: e.target.value }))}>
                <option value="low">Thấp</option>
                <option value="normal">Thường</option>
                <option value="high">Cao</option>
                <option value="urgent">Khẩn cấp</option>
              </select>
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="form-label">Shop liên quan</label>
              <select className="field" value={form.shop_id} onChange={e => { const shop = shops.find(x => x.id === e.target.value); setForm(f => ({ ...f, shop_id: e.target.value, group_id: shop?.group_id || f.group_id })); }}>
                <option value="">Chọn shop (không bắt buộc)</option>{shops.map(s => <option key={s.id} value={s.id}>{s.name} · {s.platform}</option>)}</select>{active.suggested_shop_name && !form.shop_id && <p className="mt-1 text-[10px] text-amber-700">Gợi ý shop từ nội dung: {active.suggested_shop_name}. Hãy thêm shop trước nếu chưa có trong danh mục.</p>}</div>
            <div>
              <label className="form-label">Deadline</label>
              <input type="datetime-local" className="field" value={form.deadline} onChange={e => setForm(f => ({ ...f, deadline: e.target.value }))}/>
            </div>
          </div>
          
          <div className="flex flex-wrap justify-between gap-2 border-t border-slate-100 pt-4">
            <button type="button" disabled={busy} onClick={dismiss} className="btn-secondary text-rose-600">Bỏ qua yêu cầu</button>
            <button disabled={busy || targetGroups.length === 0} className="btn-primary">{busy ? <LoaderCircle size={14} className="animate-spin"/> : <Check size={14}/>} Tạo task & phân công KAM</button>
          </div>
        </form>
      </div> : <div className="panel grid place-items-center p-8">
        <EmptyState title="Chọn một yêu cầu Lead" description="Nội dung gốc và biểu mẫu phân loại sẽ hiển thị tại đây."/>
      </div>}</div>
  </div>;
}
function TasksPage({ tasks, cams, groups, shops, onRefresh, notify }: {
    tasks: Task[];
    cams: CAM[];
    groups: Group[];
    shops: Shop[];
    onRefresh: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
}) {
    const [query, setQuery] = useState("");
    const [status, setStatus] = useState("all");
    const [camId, setCamId] = useState("all");
    const [showCreate, setShowCreate] = useState(false);
    const [active, setActive] = useState<Task | null>(null);
    const filtered = tasks.filter(t => (status === "all" || t.status === status) && (camId === "all" || t.cam_id === camId) && `${t.title} ${t.shop_name}`.toLowerCase().includes(query.toLowerCase()));
    return <div>
    <SectionHeading title="Danh sách nhiệm vụ" subtitle={`${filtered.length} / ${tasks.length} nhiệm vụ`} action={<div className="flex flex-wrap gap-2">
        <button className="btn-secondary" disabled={!tasks.length} onClick={async () => {
            if (!window.confirm(`Xóa toàn bộ ${tasks.length} nhiệm vụ? Thao tác này không thể hoàn tác.`)) return;
            try { await api.delete("/tasks"); onRefresh(); notify("Đã xóa toàn bộ nhiệm vụ."); }
            catch (error) { notify((error as Error).message, "error"); }
        }}><Trash2 size={14}/> Xóa tất cả</button>
        <button className="btn-primary" onClick={() => setShowCreate(true)}>
            <Plus size={15}/> Tạo nhiệm vụ</button>
      </div>}/>
    <div className="panel mb-4 flex flex-wrap items-center gap-2 p-3">
      <div className="flex min-w-[220px] flex-1 items-center gap-2 rounded-lg border border-slate-200 px-3 py-2">
        <Search size={15} className="text-slate-400"/>
        <input className="w-full text-xs outline-none" value={query} onChange={e => setQuery(e.target.value)} placeholder="Tìm theo tên task hoặc shop..."/>
      </div>
      <select className="field !w-auto min-w-[145px]" value={status} onChange={e => setStatus(e.target.value)}>
        <option value="all">Mọi trạng thái</option>{["new", "queued", "in_progress", "waiting_shop", "needs_check", "needs_review", "completed", "overdue", "failed"].map(x => <option key={x} value={x}>{x}</option>)}</select>
      <select className="field !w-auto min-w-[145px]" value={camId} onChange={e => setCamId(e.target.value)}>
        <option value="all">Tất cả KAM</option>{cams.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
      <button onClick={() => { setStatus("all"); setCamId("all"); setQuery(""); }} className="btn-ghost">
        <Filter size={14}/> Xóa lọc</button>
    </div>
    <div className="panel overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[900px]">
          <thead className="bg-slate-50">
            <tr>
              <th className="table-th">Tên nhiệm vụ</th>
              <th className="table-th">Shop / Sàn</th>
              <th className="table-th">KAM</th>
              <th className="table-th">Ưu tiên</th>
              <th className="table-th">Deadline</th>
              <th className="table-th">Trạng thái</th>
              <th className="table-th">Minh chứng</th><th className="table-th">Thao tác</th>
            </tr>
          </thead>
          <tbody>{filtered.map(task => <tr key={task.id} onClick={() => setActive(task)} className="cursor-pointer border-t border-slate-100 hover:bg-blue-50/40">
            <td className="table-td">
              <div className="font-semibold text-slate-800">{task.title}</div>
              <div className="mt-1 text-[10px] text-slate-400">{task.task_type} · #{task.id.slice(0, 8)}</div>
            </td>
            <td className="table-td">
              <div className="font-medium">{task.shop_name}</div>
              <div className="mt-0.5 text-[10px] text-slate-400">{task.group_name}</div>
            </td>
            <td className="table-td">{task.cam_name}</td>
            <td className="table-td">
              <PriorityBadge priority={task.priority}/>
            </td>
            <td className="table-td text-xs">{fmtDate(task.deadline)}</td>
            <td className="table-td">
              <StatusBadge status={task.status}/>
            </td>
            <td className="table-td">{task.evidence_path ? <span className="inline-flex items-center gap-1 text-xs text-emerald-600">
                <FileImage size={14}/> Có ảnh</span> : <span className="text-xs text-slate-400">Chưa có</span>}</td>
            <td className="table-td"><button className="btn-ghost !px-2 !py-1 text-rose-600" title="Xóa nhiệm vụ" onClick={async (event) => {
                event.stopPropagation();
                if (!window.confirm(`Xóa nhiệm vụ “${task.title}”?`)) return;
                try { await api.delete(`/tasks/${task.id}`); if (active?.id === task.id) setActive(null); onRefresh(); notify("Đã xóa nhiệm vụ."); }
                catch (error) { notify((error as Error).message, "error"); }
            }}><Trash2 size={15}/></button></td>
          </tr>)}</tbody>
        </table>{filtered.length === 0 && <EmptyState title={tasks.length === 0 ? "Chưa có nhiệm vụ" : "Không có nhiệm vụ phù hợp"} description={tasks.length === 0 ? "Danh sách đang trống. Tạo nhiệm vụ đầu tiên khi có công việc cần theo dõi." : "Thay đổi bộ lọc hoặc tạo một nhiệm vụ mới."}/>}</div>
    </div>
    {showCreate && <TaskCreateModal cams={cams} groups={groups} shops={shops} onClose={() => setShowCreate(false)} onCreated={() => { setShowCreate(false); onRefresh(); notify("Đã tạo nhiệm vụ mới."); }}/>}
    {active && <TaskDetailDrawer task={active} onClose={() => setActive(null)} onUpdated={() => { setActive(null); onRefresh(); notify("Đã cập nhật nhiệm vụ."); }} notify={notify}/>}
  </div>;
}
type S2SItem = { item: string; model: string; shp_price: number | null; tts_price: number | null };
type S2SShopRow = { shop: string; group_id: string | null; items: S2SItem[] };
const vnd = (value: number | null) => value == null ? "—" : `${value.toLocaleString("vi-VN")}đ`;
function S2SPage({ groups, onRefresh, notify, openTasks }: {
    groups: Group[];
    onRefresh: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
    openTasks: () => void;
}) {
    const [sheetUrl, setSheetUrl] = useState("");
    const [file, setFile] = useState<File | null>(null);
    const [busy, setBusy] = useState(false);
    const [preview, setPreview] = useState<{ shops: S2SShopRow[]; warnings: string[]; total_rows: number; uncompetitive: number; service_account: string } | null>(null);
    const [deadline, setDeadline] = useState(() => localDateTimeValue(new Date(Date.now() + 2 * 86400000)));
    const [count, setCount] = useState("1");
    const [interval, setIntervalSec] = useState("86400");
    const targets = groups.filter(g => g.is_active && !g.is_lead_source && g.cam_id && g.account_id);
    const read = async () => {
        const data = new FormData();
        if (file) data.append("file", file); else data.append("sheet_url", sheetUrl);
        setBusy(true);
        try { const r = await api.post("/s2s/preview", data); setPreview(r.data); }
        catch (e) { notify((e as Error).message, "error"); setPreview(null); }
        finally { setBusy(false); }
    };
    const setGroup = (index: number, groupId: string) => setPreview(p => p && ({ ...p, shops: p.shops.map((s, i) => i === index ? { ...s, group_id: groupId || null } : s) }));
    const ready = preview?.shops.filter(s => s.group_id) ?? [];
    const create = async () => {
        if (!ready.length) { notify("Chọn nhóm Zalo cho ít nhất một shop.", "error"); return; }
        setBusy(true);
        try {
            const r = await api.post("/s2s/tasks", { shops: ready, deadline: new Date(deadline).toISOString(), message_count: Math.max(1, Number(count) || 1), message_interval_seconds: Math.max(5, Number(interval) || 86400), source: file?.name || sheetUrl });
            const failed = r.data.failed as { shop: string; error: string }[];
            notify(`Đã tạo ${r.data.created.length} nhiệm vụ S2S${failed.length ? `; lỗi ${failed.length}: ${failed.map(f => `${f.shop} (${f.error})`).join(", ")}` : ""}. Tin đầu nằm trong Automation & Queue chờ duyệt.`, failed.length ? "error" : "success");
            onRefresh();
            if (!failed.length) { setPreview(null); openTasks(); }
        }
        catch (e) { notify((e as Error).message, "error"); }
        finally { setBusy(false); }
    };
    return <div className="space-y-4">
    <div className="panel p-5">
      <SectionHeading title="1. Nguồn dữ liệu S2S" subtitle="Dán link Google Sheet (chia sẻ cho email service account của hệ thống, hoặc Bất kỳ ai có đường liên kết) hoặc tải file CSV/XLSX. Hệ thống tự tìm cột Price comp status và lọc SKU Uncompetitive."/>
      <div className="grid gap-3 md:grid-cols-[1fr_auto_auto] md:items-end">
        <div><label className="form-label">Link Google Sheet (tab chứa dữ liệu SKU)</label><input className="field" placeholder="https://docs.google.com/spreadsheets/d/.../edit#gid=..." value={sheetUrl} onChange={e => { setSheetUrl(e.target.value); setFile(null); }}/></div>
        <div><label className="form-label">Hoặc file</label><input type="file" accept=".csv,.xlsx" className="field" onChange={e => { setFile(e.target.files?.[0] ?? null); }}/></div>
        <button className="btn-primary" onClick={read} disabled={busy || (!file && !sheetUrl.trim())}>{busy ? <LoaderCircle size={14} className="animate-spin"/> : <FileSpreadsheet size={14}/>} Đọc Sheet</button>
      </div>
    </div>{preview && <div className="panel p-5">
      <SectionHeading title="2. SKU Uncompetitive theo shop" subtitle={`${preview.uncompetitive} SKU Uncompetitive / ${preview.total_rows} dòng dữ liệu · ${preview.shops.length} shop`}/>{preview.warnings.map(w => <p key={w} className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">{w}</p>)}{!file && sheetUrl.trim() && <p className={`mb-3 rounded-lg px-3 py-2 text-xs ${preview.service_account ? "bg-emerald-50 text-emerald-800" : "bg-slate-50 text-slate-600"}`}>{preview.service_account ? <>Khi nhiệm vụ chuyển <b>Hoàn thành</b>, hệ thống tự ghi "Competitive" vào cột Price comp status của từng SKU. Chia sẻ Sheet quyền <b>Người chỉnh sửa</b> cho <b className="select-all">{preview.service_account}</b>.</> : "Chưa cấu hình service account Google (GOOGLE_SERVICE_ACCOUNT_FILE) nên chưa tự ghi Competitive vào Sheet."}</p>}{preview.shops.length === 0 && <EmptyState title="Không có SKU Uncompetitive" description="Tất cả SKU trong Sheet đã Competitive."/>}
      <div className="space-y-3">{preview.shops.map((s, index) => <div key={s.shop} className="rounded-xl border border-slate-200 p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm font-bold text-slate-900">{s.shop} <span className="ml-2 badge bg-rose-50 text-rose-700">{s.items.length} SKU</span></p>
            <select className="field max-w-xs" value={s.group_id ?? ""} onChange={e => setGroup(index, e.target.value)}>
              <option value="">Chọn nhóm Zalo nhận (bỏ qua shop này)</option>{targets.map(g => <option key={g.id} value={g.id}>{g.name} · {g.cam_name}</option>)}</select>
          </div>
          <table className="mt-3 w-full text-left text-xs"><thead><tr className="text-slate-400"><th className="py-1">Sản phẩm</th><th>Phân loại</th><th className="text-right">Giá Shopee</th><th className="text-right">Giá TikTok</th></tr></thead>
            <tbody>{s.items.slice(0, 10).map((item, i) => <tr key={i} className="border-t border-slate-100"><td className="py-1.5 pr-2">{item.item || "—"}</td><td>{item.model || "—"}</td><td className="text-right font-semibold text-rose-600">{vnd(item.shp_price)}</td><td className="text-right">{vnd(item.tts_price)}</td></tr>)}</tbody></table>{s.items.length > 10 && <p className="mt-1 text-[11px] text-slate-400">... và {s.items.length - 10} SKU khác (đều có trong tin nhắn).</p>}
        </div>)}</div>
    </div>}{preview && preview.shops.length > 0 && <div className="panel p-5">
      <SectionHeading title="3. Deadline và lịch nhắc" subtitle="Mỗi shop thành một nhiệm vụ S2S. Tin đầu chờ duyệt trong Automation & Queue; nhắc trước hạn và quá hạn chạy tự động như nhiệm vụ thường."/>
      <div className="grid gap-3 md:grid-cols-3">
        <div><label className="form-label">Deadline</label><input type="datetime-local" className="field" value={deadline} onChange={e => setDeadline(e.target.value)}/></div>
        <div><label className="form-label">Số tin nhắn (gồm tin đầu)</label><input type="number" min={1} className="field" value={count} onChange={e => setCount(e.target.value)}/></div>
        <div><label className="form-label">Khoảng cách giữa các tin (giây)</label><input type="number" min={5} className="field" value={interval} onChange={e => setIntervalSec(e.target.value)}/></div>
      </div>
      <div className="mt-4 flex items-center justify-between gap-3 border-t border-slate-100 pt-4">
        <p className="text-xs text-slate-500">{ready.length}/{preview.shops.length} shop đã chọn nhóm nhận.</p>
        <button className="btn-primary" onClick={create} disabled={busy || !ready.length}>{busy ? <LoaderCircle size={14} className="animate-spin"/> : <Check size={14}/>} Tạo {ready.length} nhiệm vụ S2S</button>
      </div>
    </div>}
  </div>;
}

function PriorityBadge({ priority }: {
    priority: string;
}) {
    const cls = priority === "urgent" ? "bg-rose-50 text-rose-700" : priority === "high" ? "bg-orange-50 text-orange-700" : priority === "low" ? "bg-slate-100 text-slate-500" : "bg-blue-50 text-blue-700";
    return <span className={`badge ${cls}`}>{priority === "urgent" ? "Khẩn cấp" : priority === "high" ? "Cao" : priority === "low" ? "Thấp" : "Thường"}</span>;
}
function TaskCreateModal({ cams, groups, shops, onClose, onCreated }: {
    cams: CAM[];
    groups: Group[];
    shops: Shop[];
    onClose: () => void;
    onCreated: () => void;
}) {
    const [form, setForm] = useState({
        title: "", task_type: "general", description: "", shop_id: "",
        priority: "normal", deadline: "", drive_folder_id: "", send_mode: "immediate", send_at: "", message_count: "1", message_interval_seconds: "86400",
        product_name: "", current_price: "", target_price: "",
    });
    const [distributionType, setDistributionType] = useState<"specific" | "common">("specific");
    const [selectedGroupIds, setSelectedGroupIds] = useState<string[]>([]);
    const [selectedCamIds, setSelectedCamIds] = useState<string[]>([]);
    const [busy, setBusy] = useState(false);
    const [taskTypes, setTaskTypes] = useState<Array<{ key: string; label: string; description: string }>>([
        { key: "general", label: "Công việc chung", description: "Nhiệm vụ vận hành không thuộc loại cụ thể." },
    ]);

    useEffect(() => {
        api.get("/task-types").then(({ data }) => {
            if (Array.isArray(data) && data.length) setTaskTypes(data);
        }).catch(() => undefined);
    }, []);

    const activeGroups = groups.filter(group => group.is_active && Boolean(group.cam_id));
    const activeCams = cams.filter(cam => cam.is_active && activeGroups.some(group => group.cam_id === cam.id));
    const commonTargetGroups = activeGroups.filter(group => Boolean(group.cam_id) && selectedCamIds.includes(group.cam_id!));
    const specificTargetGroups = activeGroups.filter(group => selectedGroupIds.includes(group.id));
    const targetCount = distributionType === "common" ? commonTargetGroups.length : specificTargetGroups.length;

    const update = (key: string, value: string) => setForm(current => ({ ...current, [key]: value }));
    const toggleId = (ids: string[], id: string, setter: (next: string[]) => void) => {
        setter(ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id]);
    };
    const changeShop = (shopId: string) => {
        const shop = shops.find(item => item.id === shopId);
        setForm(current => ({ ...current, shop_id: shopId }));
        if (distributionType === "specific" && shop?.group_id && activeGroups.some(group => group.id === shop.group_id)) {
            setSelectedGroupIds(current => current.includes(shop.group_id!) ? current : [...current, shop.group_id!]);
        }
    };

    const submit = async (event: React.FormEvent) => {
        event.preventDefault();
        const groupIds = distributionType === "specific" ? selectedGroupIds : commonTargetGroups.map(group => group.id);
        if (distributionType === "specific" && groupIds.length === 0) {
            alert("Vui lòng chọn ít nhất một nhóm Zalo.");
            return;
        }
        if (distributionType === "common" && selectedCamIds.length === 0) {
            alert("Vui lòng chọn ít nhất một KAM.");
            return;
        }
        setBusy(true);
        try {
            const firstGroup = groups.find(group => group.id === groupIds[0]);
            const payload: TaskCreatePayload & { cam_id?: string | null; group_id?: string | null } = {
                title: form.title.trim(),
                task_type: form.task_type,
                description: form.description,
                shop_id: form.shop_id || null,
                distribution_type: distributionType,
                group_ids: distributionType === "specific" ? groupIds : [],
                cam_ids: distributionType === "common" ? selectedCamIds : [],
                priority: form.priority,
                deadline: form.deadline ? new Date(form.deadline).toISOString() : null,
                send_mode: form.send_mode as "immediate" | "scheduled",
                send_at: form.send_mode === "scheduled" && form.send_at ? new Date(form.send_at).toISOString() : null,
                message_count: Math.max(1, Number(form.message_count) || 1),
                message_interval_seconds: Math.max(5, Number(form.message_interval_seconds) || 86400),
                drive_folder_id: form.drive_folder_id,
                details: {
                    product_name: form.product_name,
                    current_price: form.current_price,
                    target_price: form.target_price,
                },
                group_id: firstGroup?.id || null,
                cam_id: firstGroup?.cam_id || selectedCamIds[0] || null,
            };
            const { data } = await api.post("/tasks", payload);
            const actualTargets = Array.isArray(data?.target_groups) ? data.target_groups.length : targetCount;
            onCreated();
            if (actualTargets < targetCount) {
                alert(`Đã tạo nhiệm vụ, nhưng chỉ có ${actualTargets}/${targetCount} nhóm đủ điều kiện nhận nhiệm vụ. Hãy kiểm tra trạng thái tài khoản và nhóm Zalo.`);
            }
        } catch (error) {
            alert((error as Error).message);
        } finally {
            setBusy(false);
        }
    };

    return <Modal title="Tạo nhiệm vụ mới" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <div>
          <label className="form-label">Tên nhiệm vụ *</label>
          <input autoFocus required className="field" value={form.title} onChange={event => update("title", event.target.value)} placeholder="Ví dụ: Đối chiếu giá sản phẩm..."/>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="form-label">Loại nhiệm vụ</label>
            <select className="field" value={form.task_type} onChange={event => update("task_type", event.target.value)}>
              {taskTypes.map(type => <option key={type.key} value={type.key}>{type.label}</option>)}
            </select>
          </div>
          <div>
            <label className="form-label">Ưu tiên</label>
            <select className="field" value={form.priority} onChange={event => update("priority", event.target.value)}>
              <option value="low">Thấp</option><option value="normal">Thường</option><option value="high">Cao</option><option value="urgent">Khẩn cấp</option>
            </select>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 p-3">
          <label className="form-label">Kiểu phân phối nhiệm vụ</label>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <button type="button" onClick={() => setDistributionType("specific")} className={`rounded-lg border px-3 py-2 text-sm font-semibold ${distributionType === "specific" ? "border-blue-500 bg-blue-50 text-blue-700" : "border-slate-200 text-slate-600"}`}>
              Nhiệm vụ riêng
            </button>
            <button type="button" onClick={() => setDistributionType("common")} className={`rounded-lg border px-3 py-2 text-sm font-semibold ${distributionType === "common" ? "border-blue-500 bg-blue-50 text-blue-700" : "border-slate-200 text-slate-600"}`}>
              Nhiệm vụ chung
            </button>
          </div>
          {distributionType === "specific" ? <div className="mt-3">
            <p className="mb-2 text-xs text-slate-500">Chọn một hoặc nhiều nhóm Zalo cụ thể sẽ nhận nhiệm vụ.</p>
            <div className="max-h-48 space-y-2 overflow-y-auto rounded-lg border border-slate-100 p-2">
              {activeGroups.length ? activeGroups.map(group => <label key={group.id} className="flex cursor-pointer items-start gap-2 rounded-md p-2 hover:bg-slate-50">
                <input type="checkbox" className="mt-0.5" checked={selectedGroupIds.includes(group.id)} onChange={() => toggleId(selectedGroupIds, group.id, setSelectedGroupIds)}/>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium text-slate-800">{group.name}</span>
                  <span className="block text-xs text-slate-500">{group.cam_name || "Chưa gán KAM"} · {group.account_name || "Chưa gán tài khoản"}</span>
                </span>
              </label>) : <p className="p-3 text-xs text-slate-400">Chưa có nhóm Zalo hoạt động được gán KAM.</p>}
            </div>
          </div> : <div className="mt-3">
            <p className="mb-2 text-xs text-slate-500">Chọn một hoặc nhiều KAM. Nhiệm vụ sẽ được phân phối đến tất cả nhóm Zalo đang hoạt động do các KAM đó quản lý.</p>
            <div className="space-y-2 rounded-lg border border-slate-100 p-2">
              {activeCams.length ? activeCams.map(cam => {
                const count = activeGroups.filter(group => group.cam_id === cam.id).length;
                return <label key={cam.id} className="flex cursor-pointer items-center gap-2 rounded-md p-2 hover:bg-slate-50">
                  <input type="checkbox" checked={selectedCamIds.includes(cam.id)} onChange={() => toggleId(selectedCamIds, cam.id, setSelectedCamIds)}/>
                  <span className="flex-1 text-sm font-medium text-slate-800">{cam.name}</span>
                  <span className="text-xs text-slate-500">{count} nhóm</span>
                </label>;
              }) : <p className="p-3 text-xs text-slate-400">Chưa có KAM hoạt động nào được gán nhóm Zalo.</p>}
            </div>
            <p className="mt-2 text-xs text-slate-500">Số nhóm mục tiêu hiện tại: <strong>{commonTargetGroups.length}</strong></p>
          </div>}
          <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-3 text-sm">
            <span className="text-slate-500">Số nhóm được chọn</span>
            <strong className="text-slate-800">{targetCount}</strong>
          </div>
          <p className="mt-1 text-[11px] leading-4 text-slate-400">Chỉ các nhóm đang hoạt động, có Group ID thật và tài khoản Zalo đang kết nối mới được đưa vào danh sách nhận.</p>
        </div>

        {form.task_type === "price_check" && <div className="rounded-xl border border-blue-100 bg-blue-50/60 p-3">
          <p className="mb-3 text-xs font-bold text-blue-800">Thông tin đối chiếu giá</p>
          <div className="space-y-2">
            <div><label className="form-label">Tên sản phẩm</label><input className="field" value={form.product_name} onChange={event => update("product_name", event.target.value)} placeholder="Tên sản phẩm / SKU"/></div>
            <div className="grid grid-cols-2 gap-2">
              <div><label className="form-label">Giá hiện tại</label><input className="field" value={form.current_price} onChange={event => update("current_price", event.target.value)} placeholder="219.000đ"/></div>
              <div><label className="form-label">Giá mục tiêu</label><input className="field" value={form.target_price} onChange={event => update("target_price", event.target.value)} placeholder="199.000đ"/></div>
            </div>
          </div>
        </div>}

        <div>
          <label className="form-label">Shop</label>
          <select className="field" value={form.shop_id} onChange={event => changeShop(event.target.value)}>
            <option value="">Chọn shop (không bắt buộc)</option>
            {shops.map(shop => <option key={shop.id} value={shop.id}>{shop.name} · {shop.platform}</option>)}
          </select>
        </div>
        <div>
          <label className="form-label">Deadline</label>
          <input type="datetime-local" className="field" value={form.deadline} onChange={event => update("deadline", event.target.value)} required={form.send_mode === "scheduled"}/>
          <p className="mt-1 text-[11px] text-slate-400">Nếu quá deadline 24 giờ mà chưa hoàn thành, nhiệm vụ sẽ tự động bị hủy và dừng nhắc.</p>
        </div>
        <div className="rounded-xl border border-slate-200 p-3">
          <label className="form-label">Lịch gửi tin trong thời gian nhiệm vụ</label>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="form-label">Số lượng tin nhắn cần gửi (tùy chỉnh)</label>
              <input className="field" type="number" min={1} max={10000} step={1} value={form.message_count}
                onChange={e => update("message_count", e.target.value)} />
              <p className="mt-1 text-[11px] text-slate-500">Bạn tự nhập số lượng từ 1 đến 10.000 tin cho nhiệm vụ này. Số lượng bao gồm tin đầu tiên; ví dụ nhập 8 nghĩa là hệ thống lập lịch tổng cộng 8 lần gửi.</p>
            </div>
            <div>
              <label className="form-label">Khoảng cách giữa các tin (giây)</label>
              <input className="field" type="number" min={5} max={2592000} step={1} value={form.message_interval_seconds}
                onChange={e => update("message_interval_seconds", e.target.value)} />
              <p className="mt-1 text-[11px] text-slate-500">Tối thiểu 5 giây; có thể nhập 3600 cho 1 giờ hoặc 86400 cho 1 ngày.</p>
            </div>
          </div>
          <p className="mt-2 text-[11px] text-slate-500">Các tin được tạo vào hàng duyệt theo từng mốc thời gian, không dồn tất cả vào hàng duyệt ngay từ đầu. Lịch phải kết thúc không muộn hơn deadline.</p>
        </div>
        <div className="rounded-xl border border-slate-200 p-3">
          <label className="form-label">Thời điểm đưa tin nhắn vào hàng duyệt</label>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <button type="button" onClick={() => update("send_mode", "immediate")} className={`rounded-lg border px-3 py-2 text-xs font-semibold ${form.send_mode === "immediate" ? "border-blue-500 bg-blue-50 text-blue-700" : "border-slate-200 text-slate-600"}`}>Gửi ngay</button>
            <button type="button" onClick={() => update("send_mode", "scheduled")} className={`rounded-lg border px-3 py-2 text-xs font-semibold ${form.send_mode === "scheduled" ? "border-blue-500 bg-blue-50 text-blue-700" : "border-slate-200 text-slate-600"}`}>Lên lịch</button>
          </div>
          {form.send_mode === "scheduled" && <div className="mt-3"><label className="form-label">Thời gian đưa vào hàng duyệt</label><input type="datetime-local" className="field" value={form.send_at} min={localDateTimeValue(new Date())} max={form.deadline || undefined} onChange={e => update("send_at", e.target.value)} required/><p className="mt-1 text-[11px] text-slate-500">Đến thời điểm này, hệ thống mới tạo bản nháp trong Automation & Queue. Bạn vẫn cần duyệt trước khi gửi. Thời gian không được sau deadline.</p></div>}
          {form.send_mode === "immediate" && <p className="mt-2 text-[11px] text-slate-500">Hệ thống đưa bản nháp vào hàng duyệt ngay sau khi tạo nhiệm vụ; không tự động gửi khi chưa được duyệt.</p>}
        </div>
        <div>
          <label className="form-label">Mô tả / yêu cầu</label>
          <textarea rows={3} className="field" value={form.description} onChange={event => update("description", event.target.value)} placeholder="Thông tin cần KAM xử lý..."/>
        </div>
        <div>
          <label className="form-label">Google Drive Folder ID (nếu có)</label>
          <input className="field" value={form.drive_folder_id} onChange={event => update("drive_folder_id", event.target.value)} placeholder="ID thư mục Drive riêng cho task"/>
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
          <button type="button" className="btn-secondary" onClick={onClose}>Hủy</button>
          <button className="btn-primary" disabled={busy || targetCount === 0}>{busy && <LoaderCircle size={14} className="animate-spin"/>}Tạo nhiệm vụ</button>
        </div>
      </form>
    </Modal>;
}
function TaskDetailDrawer({ task, onClose, onUpdated, notify }: {
    task: Task;
    onClose: () => void;
    onUpdated: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
}) {
    const [priority, setPriority] = useState(task.priority);
    const [busy, setBusy] = useState(false);
    const save = async () => { setBusy(true); try {
        await api.patch(`/tasks/${task.id}`, { priority });
        onUpdated();
    }
    catch (err) {
        notify((err as Error).message, "error");
    }
    finally {
        setBusy(false);
    } };
    const complete = async () => { setBusy(true); try {
        await api.patch(`/tasks/${task.id}`, { status: "completed" });
        onUpdated();
    }
    catch (err) {
        notify((err as Error).message, "error");
    }
    finally {
        setBusy(false);
    } };
    const upload = async (file?: File) => { if (!file)
        return; const data = new FormData(); data.append("file", file); setBusy(true); try {
        await api.post(`/tasks/${task.id}/evidence`, data);
        notify("Đã tải ảnh minh chứng lên.");
        onUpdated();
    }
    catch (err) {
        notify((err as Error).message, "error");
    }
    finally {
        setBusy(false);
    } };
    const capture = async () => {
        if (!navigator.mediaDevices?.getDisplayMedia) {
            notify("Trình duyệt không hỗ trợ chụp màn hình qua getDisplayMedia.", "error");
            return;
        }
        try {
            const stream = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 1 }, audio: false });
            const video = document.createElement("video");
            video.srcObject = stream;
            video.muted = true;
            await video.play();
            await new Promise(resolve => window.setTimeout(resolve, 250));
            const canvas = document.createElement("canvas");
            canvas.width = video.videoWidth;
            canvas.height = video.videoHeight;
            canvas.getContext("2d")?.drawImage(video, 0, 0, canvas.width, canvas.height);
            stream.getTracks().forEach(track => track.stop());
            const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/png"));
            if (blob)
                await upload(new File([blob], `evidence-${task.id.slice(0, 8)}-${Date.now()}.png`, { type: "image/png" }));
        }
        catch (err) {
            notify((err as Error).message || "Không thể chụp màn hình.", "info");
        }
    };
    return <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/30" onClick={onClose}>
    <aside className="h-full w-full max-w-[540px] overflow-y-auto bg-white shadow-2xl" onClick={e => e.stopPropagation()}>
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-200 bg-white px-6 py-4">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Task detail · #{task.id.slice(0, 8)}</p>
          <h3 className="mt-1 text-base font-bold text-slate-900">Chi tiết nhiệm vụ</h3>
        </div>
        <button className="btn-ghost !px-2" onClick={onClose}>
          <X size={18}/>
        </button>
      </div>
      <div className="space-y-6 p-6">
        <div>
          <h2 className="text-lg font-bold text-slate-900">{task.title}</h2>
          <p className="mt-2 text-sm leading-6 text-slate-500">{task.description || "Chưa có mô tả."}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <StatusBadge status={task.status}/>
            <PriorityBadge priority={task.priority}/>
            <span className="badge bg-slate-100 text-slate-600">{task.task_type}</span>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <InfoCard label="Shop" value={task.shop_name}/>
          <InfoCard label="KAM chính" value={task.cam_name}/>
          <InfoCard label="Nhóm chính" value={task.group_name}/>
          <InfoCard label="Tài khoản chính" value={task.account_name}/>
          <InfoCard label="Deadline" value={fmtDate(task.deadline)}/>
          <InfoCard label="Cập nhật" value={fmtDate(task.updated_at)}/>
        </div>
        {task.target_groups && task.target_groups.length > 0 && <div className="rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between">
            <h4 className="text-sm font-bold text-slate-800">Nhóm nhận nhiệm vụ</h4>
            <span className="text-xs font-semibold text-slate-500">{task.target_groups.length} nhóm</span>
          </div>
          <div className="mt-2 max-h-40 space-y-2 overflow-y-auto">
            {task.target_groups.map(group => <div key={group.id} className="rounded-lg bg-slate-50 px-3 py-2">
              <p className="text-sm font-medium text-slate-800">{group.name}</p>
              <p className="text-xs text-slate-500">{group.cam_name} · {group.account_name}</p>
            </div>)}
          </div>
        </div>}
        <div className="rounded-xl border border-slate-200 p-4">
          <h4 className="text-sm font-bold text-slate-800">Cập nhật mức độ ưu tiên</h4>
          <label className="form-label mt-3">Ưu tiên</label>
          <select className="field" value={priority} onChange={e => setPriority(e.target.value)}>{["low", "normal", "high", "urgent"].map(s => <option key={s} value={s}>{s}</option>)}</select>
          <button className="btn-primary mt-3 w-full" onClick={save} disabled={busy}>{busy && <LoaderCircle size={14} className="animate-spin"/>}Lưu mức độ ưu tiên</button>
        </div>
        <div className="rounded-xl border border-slate-200 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-bold text-slate-800">Ảnh minh chứng</h4>
            <div className="flex gap-2">
              <button className="btn-secondary !px-2.5" onClick={capture} disabled={busy}>
                <FileImage size={13}/> Chụp màn hình</button>
              <label className="btn-secondary cursor-pointer !px-2.5">
                <CloudUpload size={13}/> Tải ảnh lên<input type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={e => upload(e.target.files?.[0])}/>
              </label>
            </div>
          </div>
          <p className="mt-1 text-xs text-slate-500">Chọn ảnh chụp màn hình xác minh giá/nội dung. File được lưu local và có thể upload Drive nếu task có folder ID.</p>{task.evidence_path ? <div className="mt-4 space-y-2">
              <div className="flex items-center gap-2 text-xs text-emerald-700">
                <CheckCircle2 size={14}/> Đã có file minh chứng</div>
              <p className="break-all text-[10px] text-slate-400">{task.evidence_path}</p>{task.evidence_drive_url && <a className="inline-flex items-center gap-1 text-xs text-blue-600" href={task.evidence_drive_url} target="_blank" rel="noreferrer">Mở trong Google Drive <ExternalLink size={12}/>
                </a>}</div> : <div className="mt-4 rounded-lg border border-dashed border-slate-200 py-6 text-center text-xs text-slate-400">
              <FileImage size={22} className="mx-auto mb-2 opacity-50"/>Chưa tải ảnh minh chứng</div>}</div>
        {!["completed", "cancelled", "failed"].includes(task.status) && <button className="btn-primary w-full justify-center" disabled={busy} onClick={() => void complete()}><CheckCircle2 size={14}/> Đánh dấu hoàn thành</button>}
        <div className="rounded-xl bg-slate-50 p-4">
          <h4 className="text-xs font-bold text-slate-700">Ghi chú vận hành</h4>
          <p className="mt-2 text-xs leading-5 text-slate-500">Khi shop báo đã sửa, task chỉ được chuyển sang “Cần xác minh”. KAM cần kiểm tra lại thực tế và ảnh minh chứng trước khi đánh dấu hoàn thành.</p>
        </div>
      </div>
    </aside>
  </div>;
}
function InfoCard({ label, value }: {
    label: string;
    value: string;
}) {
    return <div className="rounded-lg bg-slate-50 p-3">
    <p className="text-[10px] font-medium uppercase tracking-wide text-slate-400">{label}</p>
    <p className="mt-1 truncate text-xs font-semibold text-slate-700">{value || "—"}</p>
  </div>;
}
function Modal({ title, onClose, children }: {
    title: string;
    onClose: () => void;
    children: React.ReactNode;
}) {
    return <div className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-slate-950/40 p-4" onMouseDown={onClose}>
    <div className="my-auto w-full max-w-[620px] rounded-2xl bg-white p-6 shadow-2xl" onMouseDown={e => e.stopPropagation()}>
      <div className="mb-5 flex items-center justify-between">
        <h3 className="text-base font-bold text-slate-900">{title}</h3>
        <button className="btn-ghost !px-2" onClick={onClose}>
          <X size={17}/>
        </button>
      </div>{children}</div>
  </div>;
}
function InfoRow({ label, value }: {
    label: string;
    value: string;
}) {
    return <div className="flex justify-between gap-2 text-[11px]">
    <span className="text-slate-400">{label}</span>
    <span className="truncate font-semibold text-slate-700">{value}</span>
  </div>;
}
function AccountsPage({ accounts, onRefresh, notify }: {
    accounts: Account[];
    onRefresh: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
}) {
    type QRViewState = {
        status: string;
        imageUrl?: string;
        error?: string;
        generation?: number;
    };
    const [adding, setAdding] = useState(false);
    const [name, setName] = useState("");
    const [label, setLabel] = useState("");
    const [busyId, setBusyId] = useState("");
    const [qrSessions, setQrSessions] = useState<Record<string, QRViewState>>({});
    const imageUrls = useRef<Record<string, string>>({});
    const pollRunIds = useRef<Record<string, number>>({});
    useEffect(() => {
        return () => {
            Object.values(imageUrls.current).forEach((url) => URL.revokeObjectURL(url));
            imageUrls.current = {};
        };
    }, []);
    const clearQrImage = (id: string) => {
        const oldUrl = imageUrls.current[id];
        if (oldUrl)
            URL.revokeObjectURL(oldUrl);
        delete imageUrls.current[id];
    };
    const pollQr = async (id: string, runId: number) => {
        let loadedGeneration = -1;
        for (let attempt = 0; attempt < 150; attempt++) {
            if (pollRunIds.current[id] !== runId)
                return;
            try {
                const { data: snapshot } = await api.get(`/accounts/${id}/qr/status`, { timeout: 10000 });
                if (snapshot.status === "connected" || snapshot.qr_status === "connected") {
                    clearQrImage(id);
                    setQrSessions((previous) => ({
                        ...previous,
                        [id]: { status: "connected" },
                    }));
                    onRefresh();
                    notify("Đăng nhập Zalo thành công.", "success");
                    return;
                }
                if (snapshot.qr_ready && snapshot.qr_generation !== loadedGeneration) {
                    const imageResponse = await api.get(`/accounts/${id}/qr`, {
                        responseType: "blob",
                        timeout: 15000,
                    });
                    const blob = imageResponse.data as Blob;
                    if (blob.type && !blob.type.startsWith("image/")) {
                        throw new Error("Gateway không trả về dữ liệu ảnh QR hợp lệ.");
                    }
                    const imageUrl = URL.createObjectURL(blob);
                    clearQrImage(id);
                    imageUrls.current[id] = imageUrl;
                    loadedGeneration = snapshot.qr_generation;
                    setQrSessions((previous) => ({
                        ...previous,
                        [id]: {
                            ...previous[id],
                            imageUrl,
                            generation: snapshot.qr_generation,
                            status: snapshot.qr_status || "ready",
                            error: snapshot.last_error || undefined,
                        },
                    }));
                }
                const status = String(snapshot.qr_status || "generating");
                if (["authenticating", "expired", "declined", "error"].includes(status)) {
                    clearQrImage(id);
                }
                setQrSessions((previous) => ({
                    ...previous,
                    [id]: {
                        ...previous[id],
                        status,
                        imageUrl: imageUrls.current[id],
                        error: snapshot.last_error || undefined,
                        generation: snapshot.qr_generation,
                    },
                }));
                if (["expired", "declined", "error"].includes(status))
                    return;
            }
            catch (error) {
                if (attempt === 149) {
                    setQrSessions((previous) => ({
                        ...previous,
                        [id]: {
                            ...previous[id],
                            status: "error",
                            error: (error as Error).message || "Không thể lấy QR từ Gateway.",
                        },
                    }));
                    return;
                }
            }
            await new Promise((resolve) => window.setTimeout(resolve, 800));
        }
        if (pollRunIds.current[id] === runId) {
            setQrSessions((previous) => ({
                ...previous,
                [id]: {
                    ...previous[id],
                    status: "timeout",
                    error: "Đã chờ QR quá lâu. Hãy thử tạo mã mới.",
                },
            }));
        }
    };
    useEffect(() => {
        accounts.forEach((account) => {
            if (account.status === "connecting" && !qrSessions[account.id]) {
                const runId = (pollRunIds.current[account.id] || 0) + 1;
                pollRunIds.current[account.id] = runId;
                setQrSessions((previous) => ({
                    ...previous,
                    [account.id]: { status: "generating" },
                }));
                void pollQr(account.id, runId);
            }
        });
    }, [accounts, qrSessions]);
    const login = async (id: string) => {
        const runId = (pollRunIds.current[id] || 0) + 1;
        pollRunIds.current[id] = runId;
        clearQrImage(id);
        setQrSessions((previous) => ({
            ...previous,
            [id]: { status: "generating" },
        }));
        setBusyId(id);
        try {
            await api.post(`/accounts/${id}/login`);
            notify("Đang tạo mã QR mới. Mã sẽ xuất hiện ngay tại thẻ tài khoản.", "info");
            void pollQr(id, runId);
        }
        catch (error) {
            setQrSessions((previous) => ({
                ...previous,
                [id]: {
                    status: "error",
                    error: (error as Error).message || "Không thể khởi tạo đăng nhập QR.",
                },
            }));
            notify((error as Error).message, "error");
        }
        finally {
            setBusyId("");
        }
    };
    const disconnect = async (id: string) => {
        pollRunIds.current[id] = (pollRunIds.current[id] || 0) + 1;
        clearQrImage(id);
        try {
            await api.post(`/accounts/${id}/disconnect`);
            setQrSessions((previous) => {
                const next = { ...previous };
                delete next[id];
                return next;
            });
            onRefresh();
            notify("Đã đăng xuất và xóa tài khoản cùng dữ liệu liên quan.");
        }
        catch (error) {
            notify((error as Error).message, "error");
        }
    };
    const add = async (e: React.FormEvent) => {
        e.preventDefault();
        if (accounts.length >= 6) {
            notify("Chỉ được thêm tối đa 6 tài khoản", "error");
            return;
        }
        try {
            await api.post("/accounts", { name, label });
            setName("");
            setLabel("");
            setAdding(false);
            onRefresh();
            notify("Đã thêm tài khoản.");
        }
        catch (e) {
            notify((e as Error).message, "error");
        }
    };
    const qrMessage = (status?: string) => {
        switch (status) {
            case "generating": return "Đang tạo mã QR mới...";
            case "ready": return "Mở Zalo trên điện thoại và quét mã QR";
            case "scanned": return "Đã quét QR. Hãy xác nhận đăng nhập trên điện thoại";
            case "authenticating": return "Đã nhận xác nhận. Đang hoàn tất đăng nhập...";
            case "expired": return "Mã QR đã hết hạn. Hãy tạo mã mới.";
            case "declined": return "Yêu cầu đăng nhập đã bị từ chối.";
            case "connected": return "Tài khoản đã kết nối.";
            case "timeout": return "Không nhận được QR đúng hạn.";
            case "error": return "Không thể tạo hoặc xác thực QR.";
            default: return "Đang chờ mã QR...";
        }
    };
    return <div>
    <SectionHeading title="Tài khoản Zalo cá nhân" subtitle="Tạo cấu hình cho từng KAM, sau đó đăng nhập QR trực tiếp từ điện thoại." action={<div className="flex flex-wrap gap-2">
        <button className="btn-secondary" onClick={async () => {
            if (!accounts.length) { notify("Không có tài khoản để đăng xuất.", "info"); return; }
            if (!window.confirm("Đăng xuất và xóa toàn bộ tài khoản Zalo cùng dữ liệu liên quan?")) return;
            try {
                await api.post("/accounts/disconnect-all");
                Object.keys(pollRunIds.current).forEach(id => { pollRunIds.current[id] += 1; clearQrImage(id); });
                setQrSessions({});
                onRefresh();
                notify("Đã đăng xuất và xóa toàn bộ tài khoản cùng dữ liệu liên quan.");
            } catch (error) { notify((error as Error).message, "error"); }
        }}><LogOut size={14}/> Đăng xuất toàn bộ</button>
        <div onClick={() => { if (accounts.length >= 6) notify("Chỉ được thêm tối đa 6 tài khoản", "error"); }}>
          <button className="btn-primary" disabled={accounts.length >= 6} onClick={() => setAdding(true)} title={accounts.length >= 6 ? "Chỉ được thêm tối đa 6 tài khoản" : undefined}>
            <Plus size={15}/> Thêm tài khoản</button>
        </div>
      </div>}/>
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{accounts.map((a, i) => {
            const qr = qrSessions[a.id];
            const canRetry = Boolean(qr && ["expired", "declined", "error", "timeout"].includes(qr.status));
            return <div key={a.id} className="panel p-5">
          <div className="flex items-start justify-between">
            <div className="flex items-center gap-3">
              <div className="grid h-11 w-11 place-items-center rounded-xl bg-blue-50 text-blue-600">
                <Smartphone size={19}/>
              </div>
              <div>
                <p className="text-sm font-bold text-slate-900">{a.name}</p>
                <p className="mt-0.5 text-[10px] text-slate-400">{a.label || `Tài khoản #${i + 1}`}</p>
              </div>
            </div>
            <StatusBadge status={a.status}/>
          </div>
          <div className="mt-4 space-y-2 rounded-lg bg-slate-50 p-3">
            <InfoRow label="Tên Zalo" value={a.zalo_display_name || (a.status === "connected" ? "Đã kết nối, chưa lấy được tên" : "Chưa kết nối")}/>
            <InfoRow label="Zalo UID" value={a.zca_user_id || "Chưa xác định"}/>
            <InfoRow label="Kết nối lần cuối" value={fmtDate(a.last_connected_at)}/>
          </div>{a.last_error && <p className="mt-3 rounded-lg bg-rose-50 p-2 text-[10px] text-rose-700">{a.last_error}</p>}<div className="mt-4 flex gap-2">
            <button onClick={() => void login(a.id)} disabled={busyId === a.id || a.status === "connected"} className="btn-primary flex-1">{busyId === a.id ? <LoaderCircle size={14} className="animate-spin"/> : <MessageCircle size={14}/>} {a.status === "connected" ? "Đã kết nối" : qr && !canRetry ? "Tạo QR mới" : "Đăng nhập bằng QR"}</button>{a.status === "connected" && <button className="btn-secondary" title="Đồng bộ nhóm Zalo thật" onClick={async () => { try {
                    const r = await api.post(`/accounts/${a.id}/sync-groups`);
                    notify(`Đồng bộ xong: ${r.data.added} nhóm mới, ${r.data.updated} cập nhật, ${r.data.skipped} bỏ qua.`);
                    onRefresh();
                }
                catch (e) { notify((e as Error).message, "error"); }
                }}><RefreshCw size={14}/></button>}
                  <button className="btn-secondary" title="Đăng xuất và xóa tài khoản" onClick={() => void disconnect(a.id)}>
                    <LogOut size={14}/>
                  </button></div>

          {qr && a.status !== "connected" && <div className="mt-4 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900">
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs font-semibold text-slate-800 dark:text-slate-100">Quét mã QR để đăng nhập</p>
              <span className={`rounded-full px-2 py-1 text-[10px] font-medium ${qr.status === "ready" ? "bg-emerald-50 text-emerald-700" :
                        qr.status === "scanned" || qr.status === "authenticating" ? "bg-blue-50 text-blue-700" :
                            ["expired", "declined", "error", "timeout"].includes(qr.status) ? "bg-rose-50 text-rose-700" :
                                "bg-amber-50 text-amber-700"}`}>
                {qr.status === "ready" ? "Chờ quét QR" :
                        qr.status === "scanned" ? "Đã quét" :
                            qr.status === "authenticating" ? "Đang xác thực" :
                                qr.status === "connected" ? "Đã kết nối" :
                                    ["expired", "declined", "error", "timeout"].includes(qr.status) ? "Cần thử lại" :
                                        "Đang xử lý"}
              </span>
            </div>

            <div className="mt-3 flex min-h-[224px] flex-col items-center justify-center rounded-lg bg-slate-50 p-3 dark:bg-slate-800">
              {qr.imageUrl ? <img src={qr.imageUrl} alt={`Mã QR đăng nhập Zalo ${a.name}`} className="h-52 w-52 rounded-lg bg-white object-contain p-1"/> : <div className="flex flex-col items-center gap-3 py-8 text-center">
                {["generating", "scanned", "authenticating"].includes(qr.status) && <LoaderCircle size={28} className="animate-spin text-blue-600"/>}
                {qr.status === "expired" && <Clock3 size={30} className="text-rose-500"/>}
                {qr.status === "declined" && <AlertCircle size={30} className="text-rose-500"/>}
                {qr.status === "error" && <AlertCircle size={30} className="text-rose-500"/>}
                <p className="max-w-[230px] text-xs text-slate-500">{qrMessage(qr.status)}</p>
              </div>}
            </div>

            <p className="mt-3 text-center text-xs text-slate-500">{qrMessage(qr.status)}</p>
            {qr.error && <p className="mt-2 rounded-lg bg-rose-50 p-2 text-[11px] text-rose-700">{qr.error}</p>}
            {canRetry && <button className="btn-primary mt-3 w-full justify-center" onClick={() => void login(a.id)} disabled={busyId === a.id}>
              <RefreshCw size={14}/> Tạo mã QR mới
            </button>}
          </div>}
        </div>;
        })}</div>
    {adding && <Modal title="Thêm tài khoản Zalo" onClose={() => setAdding(false)}>
      <form onSubmit={add} className="space-y-3">
        <div>
          <label className="form-label">Tên cấu hình *</label>
          <input className="field" required value={name} onChange={e => setName(e.target.value)} placeholder="Tên tài khoản Zalo"/>
        </div>
        <div>
          <label className="form-label">Ghi chú</label>
          <input className="field" value={label} onChange={e => setLabel(e.target.value)} placeholder="KAM phụ trách tài khoản..."/>
        </div>
        <div className="flex justify-end gap-2 pt-3">
          <button type="button" className="btn-secondary" onClick={() => setAdding(false)}>Hủy</button>
          <button className="btn-primary">Tạo cấu hình</button>
        </div>
      </form>
    </Modal>}
  </div>;
}
function TeamsPage({ cams, accounts, onRefresh, notify }: {
    cams: CAM[];
    accounts: Account[];
    onRefresh: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
}) {
    const assignAccount = async (camId: string, accountId: string) => {
        try {
            await api.patch(`/cams/${camId}`, { account_id: accountId || null });
            onRefresh();
            notify("Đã cập nhật tài khoản phụ trách KAM.");
        }
        catch (error) {
            notify((error as Error).message, "error");
        }
    };
    return <div>
      <SectionHeading title="Quản lý KAM"/>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{cams.map(c => <div key={c.id} className="panel p-5">
        <div className="flex items-start justify-between">
          <div className="flex items-center gap-3">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-indigo-50 text-indigo-600"><Users size={18}/></div>
            <div><p className="text-sm font-bold text-slate-900">{c.name}</p><p className="mt-0.5 text-[10px] text-slate-400">Vị trí KAM cố định</p></div>
          </div>
          <span className="badge bg-emerald-50 text-emerald-700">Đang hoạt động</span>
        </div>
        <div className="mt-4">
          <label className="form-label">Tài khoản Zalo phụ trách</label>
          <select className="field" value={c.account_id || ""} onChange={e => void assignAccount(c.id, e.target.value)}>
            <option value="">Chưa gán tài khoản</option>{accounts.map(a => <option key={a.id} value={a.id}>{a.name} · {a.status === "connected" ? (a.zalo_display_name || "Đã kết nối") : "Chưa kết nối"}</option>)}
          </select>
        </div>
        <div className="mt-5 grid grid-cols-2 gap-3">
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-400">Nhóm đang quản lý</p><p className="mt-1 text-xl font-bold text-slate-900">{c.group_count}<span className="text-xs font-medium text-slate-400"> / {c.max_groups}</span></p></div>
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-400">Nhiệm vụ đang mở</p><p className="mt-1 text-xl font-bold text-slate-900">{c.task_count}</p></div>
        </div>
        <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-blue-500" style={{ width: `${Math.min(100, c.group_count / c.max_groups * 100)}%` }}/></div>
        <p className="mt-2 text-[10px] text-slate-400">Đã sử dụng {Math.round(c.group_count / c.max_groups * 100)}% giới hạn nhóm</p>
      </div>)}</div>
      {cams.length !== 6 && <p className="mt-3 text-xs text-rose-600">Cảnh báo: backend hiện trả về {cams.length} KAM, trong khi cấu hình hệ thống yêu cầu đúng 6. Hãy kiểm tra quá trình khởi tạo database.</p>}
    </div>;
}
function GroupsPage({ groups, cams, accounts, onRefresh, notify }: {
    groups: Group[];
    cams: CAM[];
    accounts: Account[];
    onRefresh: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
}) {
    const [query, setQuery] = useState("");
    const [syncAccountId, setSyncAccountId] = useState("");
    const [syncing, setSyncing] = useState(false);
    const [preview, setPreview] = useState<Array<{ external_id: string; name: string; already_saved: boolean }>>([]);
    const [selectedIds, setSelectedIds] = useState<string[]>([]);
    useEffect(() => {
        if (!accounts.some(account => account.id === syncAccountId)) {
            const connected = accounts.find(account => account.status === "connected");
            setSyncAccountId(connected?.id || "");
            setPreview([]);
            setSelectedIds([]);
        }
    }, [accounts, syncAccountId]);
    const selectedAccount = accounts.find(account => account.id === syncAccountId);
    const loadPreview = async () => {
        if (!selectedAccount || selectedAccount.status !== "connected") {
            notify("Hãy chọn một tài khoản Zalo đã kết nối trước khi đồng bộ.", "error");
            return;
        }
        try {
            setSyncing(true);
            const response = await api.post(`/accounts/${syncAccountId}/groups/preview`);
            setPreview(response.data);
            setSelectedIds(response.data.map((item: { external_id: string }) => item.external_id));
            notify(`Đã tải trước ${response.data.length} nhóm. Hãy bỏ chọn các nhóm không cần lưu.`, "info");
        } catch (error) {
            notify((error as Error).message, "error");
        } finally { setSyncing(false); }
    };
    const saveSelected = async () => {
        if (!selectedAccount || selectedAccount.status !== "connected") {
            notify("Tài khoản đã ngắt kết nối. Không thể lưu nhóm.", "error");
            return;
        }
        try {
            setSyncing(true);
            const response = await api.post(`/accounts/${syncAccountId}/sync-groups`, { selected_external_ids: selectedIds });
            const result = response.data;
            notify(`Đã lưu nhóm: ${result.added} mới, ${result.updated} cập nhật, ${result.skipped} bỏ qua.`, "success");
            setPreview([]);
            setSelectedIds([]);
            onRefresh();
        } catch (error) {
            notify((error as Error).message, "error");
        } finally { setSyncing(false); }
    };
    const deleteGroup = async (group: Group) => {
        if (!window.confirm(`Xóa nhóm “${group.name}” khỏi danh sách đã đồng bộ?`)) return;
        try {
            await api.delete(`/groups/${group.id}`);
            onRefresh();
            notify("Đã xóa nhóm Zalo.");
        } catch (error) { notify((error as Error).message, "error"); }
    };
    const deleteAllGroups = async () => {
        if (!groups.length) return;
        if (!window.confirm(`Xóa toàn bộ ${groups.length} nhóm Zalo đã đồng bộ?`)) return;
        try {
            await api.delete("/groups");
            onRefresh();
            notify("Đã xóa toàn bộ nhóm Zalo.");
        } catch (error) { notify((error as Error).message, "error"); }
    };
    const toggleLead = async (g: Group) => {
        try {
            await api.patch(`/groups/${g.id}`, { is_lead_source: !g.is_lead_source });
            onRefresh();
            notify(!g.is_lead_source ? "Đã bật tiếp nhận Lead cho nhóm này." : "Đã tắt tiếp nhận Lead cho nhóm này.", "info");
        } catch (error) { notify((error as Error).message, "error"); }
    };
    const filtered = groups.filter(g => `${g.name} ${g.external_id} ${g.cam_name}`.toLowerCase().includes(query.toLowerCase()));
    return <div>
      <SectionHeading title="Nhóm Zalo" subtitle={`${groups.length} nhóm đã lưu`} action={<button className="btn-secondary" disabled={!groups.length} onClick={() => void deleteAllGroups()}><Trash2 size={14}/> Xóa toàn bộ nhóm</button>}/>
      <div className="panel mb-4 flex flex-col gap-3 p-4 sm:flex-row sm:items-end">
        <div className="min-w-0 flex-1"><label className="form-label">Tài khoản Zalo cần đồng bộ</label>
          <select className="field" value={syncAccountId} onChange={e => { setSyncAccountId(e.target.value); setPreview([]); setSelectedIds([]); }}>
            <option value="">Chọn tài khoản đã kết nối</option>{accounts.filter(account => account.status === "connected").map(account => <option key={account.id} value={account.id}>{account.name}</option>)}
          </select>
        </div>
        <button className="btn-primary shrink-0" onClick={() => void loadPreview()} disabled={syncing || !selectedAccount || selectedAccount.status !== "connected"}>
          {syncing ? <LoaderCircle size={14} className="animate-spin"/> : <RefreshCw size={14}/>} {syncing ? "Đang tải..." : "Tải danh sách nhóm"}
        </button>
      </div>
      {preview.length > 0 && <div className="panel mb-4 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div><h3 className="text-sm font-bold">Chọn nhóm cần lưu</h3><p className="text-xs text-slate-500">{selectedIds.length}/{preview.length} nhóm được chọn</p></div>
          <div className="flex gap-2">
            <button className="btn-ghost" onClick={() => setSelectedIds(preview.map(item => item.external_id))}>Chọn tất cả</button>
            <button className="btn-ghost" onClick={() => setSelectedIds([])}>Bỏ chọn</button>
            <button className="btn-primary" disabled={syncing || !selectedIds.length} onClick={() => void saveSelected()}>{syncing ? "Đang lưu..." : "Lưu nhóm đã chọn"}</button>
          </div>
        </div>
        <div className="grid max-h-64 gap-2 overflow-y-auto sm:grid-cols-2">
          {preview.map(item => <label key={item.external_id} className="flex items-center gap-2 rounded-lg border border-slate-200 p-2 text-xs">
            <input type="checkbox" checked={selectedIds.includes(item.external_id)} onChange={event => setSelectedIds(current => event.target.checked ? [...current, item.external_id] : current.filter(id => id !== item.external_id))}/>
            <span className="min-w-0 flex-1 truncate">{item.name}</span>
            {item.already_saved && <span className="text-[10px] text-slate-400">Đã lưu</span>}
          </label>)}
        </div>
      </div>}
      <div className="panel mb-4 flex items-center gap-2 p-3"><Search size={15} className="text-slate-400"/><input className="w-full text-xs outline-none" value={query} onChange={e => setQuery(e.target.value)} placeholder="Tìm nhóm hoặc Group ID..."/></div>
      <div className="panel overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[980px]"><thead className="bg-slate-50"><tr>
          <th className="table-th">Tên nhóm</th><th className="table-th">Group ID</th><th className="table-th">Tài khoản</th><th className="table-th">KAM</th><th className="table-th">Vai trò nhóm</th><th className="table-th">Thao tác</th>
        </tr></thead><tbody>{filtered.map(g => <tr key={g.id} className="border-t border-slate-100">
          <td className="table-td font-semibold">{g.name}</td><td className="table-td font-mono text-xs">{g.external_id}</td>
          <td className="table-td"><select className="field !w-[150px] !py-1.5 !text-xs" value={g.account_id || ""} onChange={async e => { try { await api.patch(`/groups/${g.id}`, { account_id: e.target.value || null }); onRefresh(); notify("Đã cập nhật tài khoản nhận nhóm."); } catch (error) { notify((error as Error).message, "error"); } }}>
            <option value="">Chưa gán</option>{accounts.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select></td>
          <td className="table-td"><select className="field !w-[130px] !py-1.5 !text-xs" value={g.cam_id || ""} onChange={async e => { try { await api.patch(`/groups/${g.id}`, { cam_id: e.target.value || null }); onRefresh(); notify("Đã cập nhật KAM phụ trách nhóm."); } catch (error) { notify((error as Error).message, "error"); } }}>
            <option value="">Chưa gán</option>{cams.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select></td>
          <td className="table-td"><button onClick={() => void toggleLead(g)} className={`badge border ${g.is_lead_source ? "border-amber-200 bg-amber-50 text-amber-700" : "border-slate-200 bg-slate-50 text-slate-500"}`}>{g.is_lead_source ? "Nhóm Lead · Đang bật" : "Nhóm vận hành · Tắt Lead"}</button></td>
          <td className="table-td"><button className="btn-ghost !px-2 !py-1 text-rose-600" title="Xóa nhóm" onClick={() => void deleteGroup(g)}><Trash2 size={15}/></button></td>
        </tr>)}</tbody></table>
        {filtered.length === 0 && <EmptyState title={groups.length ? "Không tìm thấy nhóm phù hợp" : "Chưa có nhóm Zalo"} description={groups.length ? "Thử thay đổi từ khóa tìm kiếm." : "Chọn tài khoản Zalo đã kết nối, tải danh sách và chọn nhóm cần lưu."}/>}
      </div></div>
    </div>;
}

function ShopsPage({ shops, groups, cams, onRefresh, notify }: {
    shops: Shop[];
    groups: Group[];
    cams: CAM[];
    onRefresh: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
}) {
    const [show, setShow] = useState(false);
    const [q, setQ] = useState("");
    const [form, setForm] = useState({ name: "", platform: "Shopee", shop_url: "", owner_zalo_url: "", group_id: "", cam_id: "", contact_name: "", notes: "" });
    const add = async (event: React.FormEvent) => {
        event.preventDefault();
        try {
            await api.post("/shops", {
                ...form,
                group_id: form.group_id || null,
                cam_id: form.cam_id || null,
            });
            setShow(false);
            setForm({
                name: "",
                platform: "Shopee",
                shop_url: "",
                owner_zalo_url: "",
                group_id: "",
                cam_id: "",
                contact_name: "",
                notes: "",
            });
            onRefresh();
            notify("Đã thêm shop.");
        }
        catch (error) {
            notify((error as Error).message, "error");
        }
    };
    const filtered = shops.filter(s => `${s.name} ${s.platform} ${s.cam_name}`.toLowerCase().includes(q.toLowerCase()));
    return <div>
    <SectionHeading title="Danh mục shop" subtitle={`${shops.length} shop đã khai báo trong hệ thống`} action={<button className="btn-primary" onClick={() => setShow(true)}>
        <Plus size={15}/> Thêm shop</button>}/>
    <div className="panel mb-4 flex items-center gap-2 p-3">
      <Search size={15} className="text-slate-400"/>
      <input className="w-full text-xs outline-none" value={q} onChange={e => setQ(e.target.value)} placeholder="Tìm shop..."/>
    </div>
    <div className="panel overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px]">
          <thead className="bg-slate-50">
            <tr>
              <th className="table-th">Shop</th>
              <th className="table-th">Sàn</th>
              <th className="table-th">Nhóm Zalo</th>
              <th className="table-th">KAM</th>
              <th className="table-th">Liên hệ</th>
              <th className="table-th">Website</th>
              <th className="table-th">Zalo chủ shop</th>
            </tr>
          </thead>
          <tbody>{filtered.map(s => <tr key={s.id} className="border-t border-slate-100">
            <td className="table-td font-semibold">{s.name}</td>
            <td className="table-td">
              <span className="badge bg-slate-100 text-slate-600">{s.platform}</span>
            </td>
            <td className="table-td">{s.group_name}</td>
            <td className="table-td">{s.cam_name}</td>
            <td className="table-td">{s.contact_name || "—"}</td>
            <td className="table-td">{s.shop_url ? <a className="text-xs text-blue-600" href={s.shop_url} target="_blank" rel="noreferrer">Mở shop <ExternalLink size={11} className="inline"/>
              </a> : "—"}</td>
            <td className="table-td">{s.owner_zalo_url ? <a className="text-xs text-blue-600" href={s.owner_zalo_url} target="_blank" rel="noreferrer">Mở Zalo <ExternalLink size={11} className="inline"/></a> : "—"}</td>
          </tr>)}</tbody>
        </table>{filtered.length === 0 && <EmptyState title="Chưa có shop" description="Thêm shop hoặc đồng bộ danh sách từ Google Sheets."/>}</div>
    </div>{show && <Modal title="Thêm shop" onClose={() => setShow(false)}>
      <form onSubmit={add} className="space-y-3">
        <div>
          <label className="form-label">Tên shop *</label>
          <input className="field" required value={form.name} onChange={e => setForm(f => ({ ...f, name: e.target.value }))}/>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="form-label">Sàn</label>
            <select className="field" value={form.platform} onChange={e => setForm(f => ({ ...f, platform: e.target.value }))}>
              <option>Shopee</option>
              <option>TikTok Shop</option>
              <option>Lazada</option>
              <option>Khác</option>
            </select>
          </div>
          <div>
            <label className="form-label">Người liên hệ</label>
            <input className="field" value={form.contact_name} onChange={e => setForm(f => ({ ...f, contact_name: e.target.value }))}/>
          </div>
        </div>
        <div>
          <label className="form-label">Shop URL</label>
          <input className="field" value={form.shop_url} onChange={e => setForm(f => ({ ...f, shop_url: e.target.value }))}/>
        </div>
        <div>
          <label className="form-label">Link Zalo chủ shop</label>
          <input className="field" type="url" value={form.owner_zalo_url} onChange={e => setForm(f => ({ ...f, owner_zalo_url: e.target.value }))} placeholder="https://zalo.me/..."/>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="form-label">Nhóm Zalo</label>
            <select className="field" value={form.group_id} onChange={e => { const g = groups.find(x => x.id === e.target.value); setForm(f => ({ ...f, group_id: e.target.value, cam_id: g?.cam_id || f.cam_id })); }}>
              <option value="">Chưa gán</option>{groups.map(g => <option key={g.id} value={g.id}>{g.name}</option>)}</select>
          </div>
          <div>
            <label className="form-label">KAM</label>
            <select className="field" value={form.cam_id} onChange={e => setForm(f => ({ ...f, cam_id: e.target.value }))}>
              <option value="">Chưa gán</option>{cams.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
          </div>
        </div>
        <div>
          <label className="form-label">Ghi chú</label>
          <textarea className="field" rows={2} value={form.notes} onChange={e => setForm(f => ({ ...f, notes: e.target.value }))}/>
        </div>
        <div className="flex justify-end gap-2 pt-3">
          <button type="button" className="btn-secondary" onClick={() => setShow(false)}>Hủy</button>
          <button className="btn-primary">Lưu shop</button>
        </div>
      </form>
    </Modal>}</div>;
}
function AutomationPage({ outbox, settings, onRefresh, notify }: {
    outbox: OutboxItem[];
    settings: any;
    onRefresh: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
}) {
    const [auto, setAuto] = useState(Boolean(settings?.auto_send_reminders));
    const [busyId, setBusyId] = useState("");
    useEffect(() => setAuto(Boolean(settings?.auto_send_reminders)), [settings?.auto_send_reminders]);
    const toggle = async () => {
        try {
            await api.patch("/settings", { auto_send_reminders: !auto });
            setAuto(!auto);
            notify(!auto ? "Đã bật tự động duyệt nhắc việc." : "Đã tắt tự động duyệt nhắc việc.", "info");
            onRefresh();
        }
        catch (error) {
            notify((error as Error).message, "error");
        }
    };
    const approve = async (item: OutboxItem) => {
        setBusyId(item.id);
        try {
            await api.post(`/outbox/${item.id}/approve`);
            notify("Đã duyệt. Tin nhắn sẽ được gửi khi tài khoản kết nối.");
            onRefresh();
        }
        catch (error) {
            notify((error as Error).message, "error");
        }
        finally {
            setBusyId("");
        }
    };
    const cancel = async (item: OutboxItem) => {
        try {
            await api.post(`/outbox/${item.id}/cancel`);
            notify("Đã hủy tin nhắn.");
            onRefresh();
        }
        catch (error) {
            notify((error as Error).message, "error");
        }
    };
    return <div className="space-y-5">
    <SectionHeading title="Hàng đợi gửi tin nhắn" />
    <div className="panel p-5">
      <div className="flex items-start justify-between">
        <div>
          <h3 className="text-sm font-bold text-slate-900">Quy tắc nhắc việc</h3>
          <p className="mt-1 text-xs text-slate-500">Hệ thống kiểm tra deadline định kỳ.</p>
        </div>
        <div className="rounded-lg bg-amber-50 p-2 text-amber-600">
          <Clock3 size={17}/>
        </div>
      </div>
      <div className="mt-5 flex items-center justify-between rounded-xl bg-slate-50 p-4">
        <div>
          <p className="text-xs font-semibold text-slate-800">Tự động duyệt nhắc việc</p>
          <p className="mt-1 max-w-2xl text-[11px] leading-5 text-slate-500">Khi bật, nhắc deadline hợp lệ được đưa thẳng vào hàng gửi. Tin nhắn do nhân viên soạn vẫn cần được duyệt riêng.</p>
        </div>
        <button onClick={toggle} role="switch" aria-checked={auto} className={`relative h-6 w-11 shrink-0 rounded-full transition ${auto ? "bg-blue-600" : "bg-slate-300"}`}>
          <span className={`absolute top-1 h-4 w-4 rounded-full bg-white shadow transition ${auto ? "left-6" : "left-1"}`}/>
        </button>
      </div>
      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
        <InfoCard label="Nhắc lần 1" value={`${settings?.reminder_first_hours_before ?? 24} giờ trước hạn`}/>
        <InfoCard label="Nhắc lần 2" value={`${settings?.reminder_second_hours_before ?? 2} giờ trước hạn`}/>
        <InfoCard label="Nhắc quá hạn" value={`${settings?.overdue_reminder_hours_after ?? 23} giờ sau hạn`}/>
      </div>
    </div>
    <div className="panel overflow-hidden">
      <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
        <div>
          <h3 className="text-sm font-bold text-slate-900">Danh sách tin nhắn</h3>
          <p className="mt-1 text-[11px] text-slate-500">{outbox.length} tin nhắn · kết quả chưa rõ cần kiểm tra trước khi gửi lại</p>
        </div>
        <button onClick={onRefresh} className="btn-secondary">
          <RefreshCw size={14}/> Làm mới</button>
      </div>
      <div className="divide-y divide-slate-100">{outbox.map((item) => <div key={item.id} className="flex flex-wrap items-start gap-4 p-4">
          <div className="mt-1 grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-slate-100 text-slate-500">
            <MessageSquare size={16}/>
          </div>
          <div className="min-w-[220px] flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-xs font-bold text-slate-800">{item.task_title || "Tin nhắn vận hành"}</p>
              <StatusBadge status={item.state}/>
            </div>
            <p className="mt-1 text-xs leading-5 text-slate-600">{item.content}</p>
            <p className="mt-2 text-[10px] text-slate-400">{item.account_name} · {item.thread_type} · {fmtDate(item.created_at)}</p>{item.last_error && <p className="mt-1 text-[10px] text-rose-600">{item.last_error}</p>}</div>
          <div className="flex gap-2">{["pending", "failed"].includes(item.state) && <button disabled={busyId === item.id} onClick={() => approve(item)} className="btn-primary !px-3 !py-1.5">{busyId === item.id ? <LoaderCircle size={13} className="animate-spin"/> : <Check size={13}/>}Duyệt gửi</button>}{["pending", "failed", "approved"].includes(item.state) && <button onClick={() => cancel(item)} className="btn-secondary !px-3 !py-1.5">Hủy</button>}</div>
        </div>)}{outbox.length === 0 && <EmptyState title="Chưa có tin nhắn trong hàng đợi" description="Tin nhắn từ quy trình vận hành sẽ xuất hiện tại đây."/>}</div>
    </div>
  </div>;
}
function LogsPage({ logs }: {
    logs: ActivityItem[];
}) {
    const [q, setQ] = useState("");
    const [level, setLevel] = useState("all");
    const rows = logs.filter(x => (level === "all" || x.level === level) && `${x.message} ${x.event_type}`.toLowerCase().includes(q.toLowerCase()));
    return <div>
    <SectionHeading title="Activity logs"/>
    <div className="panel mb-4 flex flex-wrap gap-2 p-3">
      <div className="flex min-w-[220px] flex-1 items-center gap-2 rounded-lg border border-slate-200 px-3">
        <Search size={14} className="text-slate-400"/>
        <input className="w-full py-2 text-xs outline-none" value={q} onChange={e => setQ(e.target.value)} placeholder="Tìm event..."/>
      </div>
      <select className="field !w-auto" value={level} onChange={e => setLevel(e.target.value)}>
        <option value="all">Tất cả mức độ</option>
        <option value="info">Info</option>
        <option value="warning">Warning</option>
        <option value="error">Error</option>
      </select>
    </div>
    <div className="panel overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px]">
          <thead className="bg-slate-50">
            <tr>
              <th className="table-th">Thời gian</th>
              <th className="table-th">Level</th>
              <th className="table-th">Event</th>
              <th className="table-th">Nội dung</th>
              <th className="table-th">Entity</th>
            </tr>
          </thead>
          <tbody>{rows.map(x => <tr key={x.id} className="border-t border-slate-100">
            <td className="table-td text-xs">{fmtDate(x.created_at)}</td>
            <td className="table-td">
              <span className={`badge ${x.level === "error" ? "bg-rose-50 text-rose-700" : x.level === "warning" ? "bg-amber-50 text-amber-700" : "bg-blue-50 text-blue-700"}`}>{x.level}</span>
            </td>
            <td className="table-td font-mono text-[10px]">{x.event_type}</td>
            <td className="table-td max-w-[460px] whitespace-normal text-xs">{x.message}</td>
            <td className="table-td text-[10px] text-slate-400">{x.entity_type || "—"}</td>
          </tr>)}</tbody>
        </table>{rows.length === 0 && <EmptyState title="Không có event" description="Event log sẽ xuất hiện tại đây khi hệ thống hoạt động."/>}</div>
    </div>
  </div>;
}
type AutoReplyRule = {
    id: string;
    title: string;
    keywords: string[];
    answer: string;
    enabled: boolean;
};
type AutoReplyImportMode = "append" | "replace";
const MAX_RULE_FILE_SIZE = 5 * 1024 * 1024;
const RULE_FILE_ACCEPTED_EXTENSIONS = [".xlsx", ".csv"];
function AutoReplyPage({ groups, notify, }: {
    groups: Group[];
    notify: (message: string, type?: "success" | "error" | "info") => void;
}) {
    const [enabled, setEnabled] = useState(false);
    const [selectedGroups, setSelectedGroups] = useState<string[]>([]);
    const [rules, setRules] = useState<AutoReplyRule[]>([]);
    const [loadingRules, setLoadingRules] = useState(true);
    const [saving, setSaving] = useState(false);
    const [keywordDrafts, setKeywordDrafts] = useState<Record<string, string>>({});
    // State quản lý việc nhập quy tắc từ file Excel hoặc CSV.
    const [ruleFile, setRuleFile] = useState<File | null>(null);
    const [fileInputKey, setFileInputKey] = useState(0);
    const [importPreview, setImportPreview] = useState<AutoReplyRule[]>([]);
    const [importWarnings, setImportWarnings] = useState<string[]>([]);
    const [importing, setImporting] = useState(false);
    const [importMode, setImportMode] = useState<AutoReplyImportMode>("append");
    const eligibleGroups = groups.filter((group) => group.is_active &&
        group.account_id &&
        !group.external_id.startsWith("DEMO-"));
    useEffect(() => {
        api
            .get("/auto-replies")
            .then((response) => {
            setEnabled(Boolean(response.data.enabled));
            setSelectedGroups(Array.isArray(response.data.group_ids)
                ? response.data.group_ids
                : []);
            setRules(Array.isArray(response.data.rules) ? response.data.rules : []);
        })
            .catch((error) => notify((error as Error).message, "error"))
            .finally(() => setLoadingRules(false));
    }, []);
    const updateRule = (id: string, patch: Partial<AutoReplyRule>) => {
        setRules((current) => current.map((rule) => rule.id === id ? { ...rule, ...patch } : rule));
    };
    const addRule = () => {
        setRules((current) => [
            ...current,
            {
                id: `rule-${Date.now()}`,
                title: "Quy tắc mới",
                keywords: [],
                answer: "",
                enabled: true,
            },
        ]);
    };
    const removeRule = (id: string) => {
        setRules((current) => current.filter((rule) => rule.id !== id));
        setKeywordDrafts((current) => {
            const next = { ...current };
            delete next[id];
            return next;
        });
    };
    const toggleGroup = (id: string) => {
        setSelectedGroups((current) => current.includes(id)
            ? current.filter((value) => value !== id)
            : [...current, id]);
    };
    const handleRuleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
        const selectedFile = event.target.files?.[0] ?? null;
        setRuleFile(null);
        setImportPreview([]);
        setImportWarnings([]);
        if (!selectedFile) {
            return;
        }
        const lowerCaseName = selectedFile.name.toLowerCase();
        const hasSupportedExtension = RULE_FILE_ACCEPTED_EXTENSIONS.some((extension) => lowerCaseName.endsWith(extension));
        if (!hasSupportedExtension) {
            notify("Chỉ hỗ trợ file Excel .xlsx hoặc file .csv.", "error");
            event.target.value = "";
            return;
        }
        if (selectedFile.size > MAX_RULE_FILE_SIZE) {
            notify("Dung lượng file không được vượt quá 5 MB.", "error");
            event.target.value = "";
            return;
        }
        setRuleFile(selectedFile);
    };
    const previewRuleFile = async () => {
        if (!ruleFile) {
            notify("Vui lòng chọn file quy tắc trước.", "error");
            return;
        }
        const formData = new FormData();
        formData.append("file", ruleFile);
        setImporting(true);
        try {
            // Backend cần cung cấp endpoint này và trả về { rules, warnings }.
            const response = await api.post("/auto-replies/import/preview", formData);
            const rawRules: unknown[] = Array.isArray(response.data?.rules)
                ? response.data.rules
                : [];
            const parsedRules = rawRules.flatMap((item, index) => {
                if (!item || typeof item !== "object") {
                    return [];
                }
                const candidate = item as Partial<AutoReplyRule>;
                const title = String(candidate.title ?? "").trim();
                const answer = String(candidate.answer ?? "").trim();
                const keywords = Array.isArray(candidate.keywords)
                    ? candidate.keywords
                        .map((keyword) => String(keyword).trim())
                        .filter(Boolean)
                    : [];
                if (!title || !answer || keywords.length === 0) {
                    return [];
                }
                return [
                    {
                        id: String(candidate.id ?? `import-${Date.now()}-${index}`),
                        title,
                        keywords,
                        answer,
                        enabled: candidate.enabled !== false,
                    },
                ];
            });
            const warnings = Array.isArray(response.data?.warnings)
                ? response.data.warnings.filter((warning: unknown): warning is string => typeof warning === "string")
                : [];
            setImportPreview(parsedRules);
            setImportWarnings(warnings);
            if (parsedRules.length === 0) {
                notify("Không tìm thấy quy tắc hợp lệ trong file. Hãy kiểm tra nội dung file.", "error");
                return;
            }
            notify(`Đã đọc được ${parsedRules.length} quy tắc hợp lệ.`, "success");
        }
        catch (error) {
            setImportPreview([]);
            notify((error as Error).message, "error");
        }
        finally {
            setImporting(false);
        }
    };
    const applyImportedRules = () => {
        if (importPreview.length === 0) {
            notify("Không có quy tắc hợp lệ để nhập.", "error");
            return;
        }
        // Tạo ID mới để tránh trùng ID với quy tắc đang có.
        const importedRules = importPreview.map((rule, index) => ({
            ...rule,
            id: `import-${Date.now()}-${index}`,
        }));
        if (importMode === "replace") {
            setRules(importedRules);
            setKeywordDrafts({});
        }
        else {
            setRules((current) => [...current, ...importedRules]);
        }
        setImportPreview([]);
        setImportWarnings([]);
        setRuleFile(null);
        setFileInputKey((current) => current + 1);
        notify(`Đã đưa ${importedRules.length} quy tắc vào danh sách nháp. Hãy lưu cấu hình để áp dụng.`, "info");
    };
    const save = async () => {
        const normalizedRules = rules.map((rule) => ({
            ...rule,
            title: rule.title.trim(),
            answer: rule.answer.trim(),
            keywords: (keywordDrafts[rule.id] ?? rule.keywords.join(", "))
                .split(",")
                .map((keyword) => keyword.trim())
                .filter(Boolean),
        }));
        const invalidRule = normalizedRules.find((rule) => !rule.title || !rule.answer || rule.keywords.length === 0);
        if (invalidRule) {
            notify(`Quy tắc "${invalidRule.title || "Chưa đặt tên"}" cần có tên, từ khóa và nội dung trả lời.`, "error");
            return;
        }
        setSaving(true);
        try {
            const response = await api.put("/auto-replies", {
                enabled,
                group_ids: selectedGroups,
                rules: normalizedRules,
            });
            setEnabled(Boolean(response.data.enabled));
            setSelectedGroups(Array.isArray(response.data.group_ids)
                ? response.data.group_ids
                : []);
            setRules(Array.isArray(response.data.rules) ? response.data.rules : []);
            setKeywordDrafts({});
            notify("Đã lưu cấu hình bot phản hồi seller.");
        }
        catch (error) {
            notify((error as Error).message, "error");
        }
        finally {
            setSaving(false);
        }
    };
    return (<div className="space-y-5">
      {/* Tổng quan trạng thái bot */}
      <section className="panel p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="grid h-11 w-11 place-items-center rounded-xl bg-violet-50 text-violet-600">
              <Bot size={21}/>
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900">
                Bot phản hồi seller
              </h2>
              <p className="mt-1 text-xs text-slate-500">
                Chọn câu trả lời phù hợp theo hướng dẫn đã nạp và tag đúng
                người gửi trong nhóm.
              </p>
            </div>
          </div>

          <label className="flex items-center gap-3 text-sm font-semibold text-slate-700">
            <span>{enabled ? "Đang bật" : "Đang tắt"}</span>
            <button type="button" role="switch" aria-checked={enabled} onClick={() => setEnabled((value) => !value)} className={`relative h-7 w-12 rounded-full transition ${enabled ? "bg-emerald-600" : "bg-slate-300"}`}>
              <span className={`absolute top-1 h-5 w-5 rounded-full bg-white shadow transition ${enabled ? "left-6" : "left-1"}`}/>
            </button>
          </label>
        </div>

        <div className="mt-5 grid gap-3 md:grid-cols-3">
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="text-xs font-semibold text-slate-800">
              1. Nhận câu hỏi
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              Đọc tin nhắn seller trong nhóm được bật.
            </p>
          </div>

          <div className="rounded-xl bg-slate-50 p-3">
            <p className="text-xs font-semibold text-slate-800">
              2. Chọn hướng dẫn phù hợp
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              So khớp từ khóa với các quy tắc và câu trả lời mẫu.
            </p>
          </div>

          <div className="rounded-xl bg-slate-50 p-3">
            <p className="text-xs font-semibold text-slate-800">
              3. Tag và phản hồi
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              Tạo tin nhắn có mention đúng UID người gửi và đưa vào hàng gửi.
            </p>
          </div>
        </div>

        <p className="mt-4 text-[11px] leading-5 text-slate-500">Bot chỉ hoạt động khi được bật</p>
      </section>

      {/* Nhập quy tắc từ file */}
      <section className="panel p-5">
        <div className="mb-4">
          <h3 className="text-sm font-bold text-slate-900">
            Nhập quy tắc từ file
          </h3>
          <p className="mt-1 text-[11px] text-slate-500">
            Tải file Excel (.xlsx) hoặc CSV để nhập nhiều quy tắc cùng lúc.
            Hệ thống sẽ đọc và hiển thị bản xem trước trước khi áp dụng.
          </p>
        </div>

        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_220px_auto]">
          <div className="min-w-0">
            <label className="form-label" htmlFor="auto-reply-rule-file">
              Chọn file quy tắc
            </label>
            <input key={fileInputKey} id="auto-reply-rule-file" type="file" accept=".xlsx,.csv" className="field" onChange={handleRuleFileChange} disabled={importing || loadingRules}/>
            <p className="mt-1 text-[10px] text-slate-400">
              Tối đa 5 MB. Mỗi dòng trong file tương ứng với một quy tắc.
            </p>
          </div>

          <div>
            <label className="form-label" htmlFor="auto-reply-import-mode">
              Cách nhập quy tắc
            </label>
            <select id="auto-reply-import-mode" className="field" value={importMode} onChange={(event) => setImportMode(event.target.value as AutoReplyImportMode)} disabled={importing}>
              <option value="append">Thêm vào danh sách hiện tại</option>
              <option value="replace">Thay thế danh sách hiện tại</option>
            </select>
          </div>

          <div className="flex items-end">
            <button type="button" className="btn-primary w-full" onClick={() => void previewRuleFile()} disabled={!ruleFile || importing || loadingRules}>
              {importing ? (<LoaderCircle size={14} className="animate-spin"/>) : (<CloudUpload size={14}/>)}
              Đọc file
            </button>
          </div>
        </div>

        {ruleFile && (<div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-500">
            <FileSpreadsheet size={15}/>
            <span className="break-all">{ruleFile.name}</span>
            <span>· {(ruleFile.size / 1024).toFixed(1)} KB</span>
          </div>)}

        {importWarnings.length > 0 && (<div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3">
            <p className="text-xs font-semibold text-amber-800">
              Cảnh báo khi đọc file
            </p>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              {importWarnings.map((warning, index) => (<li key={`${index}-${warning}`} className="text-xs text-amber-700">
                  {warning}
                </li>))}
            </ul>
          </div>)}

        {importPreview.length > 0 && (<div className="mt-4 rounded-xl border border-slate-200 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-bold text-slate-800">
                  Xem trước quy tắc được nhập
                </h4>
                <p className="mt-1 text-[11px] text-slate-500">
                  Đọc được {importPreview.length} quy tắc hợp lệ.
                </p>
              </div>
              <span className="badge bg-emerald-50 text-emerald-700">
                {importPreview.length} quy tắc
              </span>
            </div>

            {importMode === "replace" && (<p className="mt-3 rounded-lg bg-amber-50 p-3 text-xs leading-5 text-amber-800">
                Chế độ thay thế: khi áp dụng, danh sách quy tắc đang có sẽ được
                thay bằng các quy tắc trong file. Thay đổi chỉ được lưu chính
                thức khi bạn nhấn “Lưu cấu hình bot”.
              </p>)}

            <div className="mt-3 max-h-[360px] space-y-2 overflow-y-auto">
              {importPreview.map((rule, index) => (<div key={rule.id} className="rounded-lg bg-slate-50 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs font-semibold text-slate-800">
                      {index + 1}. {rule.title}
                    </p>
                    <span className={`badge ${rule.enabled
                    ? "bg-emerald-50 text-emerald-700"
                    : "bg-slate-200 text-slate-600"}`}>
                      {rule.enabled ? "Đang bật" : "Đang tắt"}
                    </span>
                  </div>
                  <p className="mt-2 text-[11px] text-slate-500">
                    <strong>Từ khóa:</strong> {rule.keywords.join(", ")}
                  </p>
                  <p className="mt-2 whitespace-pre-wrap text-xs leading-5 text-slate-600">
                    {rule.answer}
                  </p>
                </div>))}
            </div>

            <div className="mt-4 flex flex-wrap justify-end gap-2">
              <button type="button" className="btn-secondary" onClick={() => {
                setImportPreview([]);
                setImportWarnings([]);
            }}>
                Bỏ bản xem trước
              </button>
              <button type="button" className="btn-primary" onClick={applyImportedRules}>
                <Check size={14}/>
                Áp dụng vào danh sách
              </button>
            </div>
          </div>)}
      </section>

      {/* Chọn nhóm được phép phản hồi */}
      <section className="panel p-5">
        <div className="mb-4 flex items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              Nhóm Zalo được phép phản hồi
            </h3>
            <p className="mt-1 text-[11px] text-slate-500">
              Chỉ các nhóm được chọn mới kích hoạt bot.
            </p>
          </div>
          <span className="badge bg-slate-100 text-slate-600">
            {selectedGroups.length} nhóm đã chọn
          </span>
        </div>

        {eligibleGroups.length > 0 ? (<div className="grid gap-2 sm:grid-cols-2">
            {eligibleGroups.map((group) => (<label key={group.id} className="flex cursor-pointer items-center gap-3 rounded-lg border border-slate-200 p-3 hover:bg-slate-50">
                <input type="checkbox" checked={selectedGroups.includes(group.id)} onChange={() => toggleGroup(group.id)} className="h-4 w-4 rounded border-slate-300"/>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-xs font-semibold text-slate-800">
                    {group.name}
                  </span>
                  <span className="mt-0.5 block text-[10px] text-slate-400">
                    {group.account_name} · {group.cam_name}
                  </span>
                </span>
              </label>))}
          </div>) : (<EmptyState title="Chưa có nhóm Zalo" description="Đồng bộ nhóm từ tài khoản và ánh xạ vào KAM trước khi chọn nhóm."/>)}
      </section>

      {/* Danh sách quy tắc */}
      <section className="panel p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              Kho câu trả lời mẫu
            </h3>
            <p className="mt-1 text-[11px] text-slate-500">
              Mỗi quy tắc gồm từ khóa nhận diện và nội dung trả lời đã được
              chuẩn bị trước.
            </p>
          </div>
          <button type="button" onClick={addRule} className="btn-secondary">
            <Plus size={14}/>
            Thêm quy tắc
          </button>
        </div>

        {loadingRules ? (<div className="py-8 text-center text-xs text-slate-500">
            <LoaderCircle size={16} className="mr-2 inline animate-spin"/>
            Đang tải hướng dẫn...
          </div>) : (<div className="space-y-4">
            {rules.map((rule, index) => (<div key={rule.id} className="rounded-xl border border-slate-200 p-4">
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <span className="grid h-7 w-7 place-items-center rounded-lg bg-slate-100 text-xs font-bold text-slate-600">
                    {index + 1}
                  </span>
                  <input className="field min-w-0 flex-1 !py-1.5 font-semibold" value={rule.title} onChange={(event) => updateRule(rule.id, { title: event.target.value })} placeholder="Tên quy tắc"/>
                  <label className="flex items-center gap-1.5 text-[11px] text-slate-500">
                    <input type="checkbox" checked={rule.enabled} onChange={(event) => updateRule(rule.id, { enabled: event.target.checked })}/>
                    Bật
                  </label>
                  <button type="button" onClick={() => removeRule(rule.id)} className="btn-ghost !px-2 text-rose-600" title="Xóa quy tắc" aria-label={`Xóa quy tắc ${rule.title}`}>
                    <X size={15}/>
                  </button>
                </div>

                <div className="grid gap-3 md:grid-cols-2">
                  <div>
                    <label className="form-label">
                      Từ khóa (phân cách bằng dấu phẩy)
                    </label>
                    <input className="field" value={keywordDrafts[rule.id] ?? rule.keywords.join(", ")} onChange={(event) => setKeywordDrafts((current) => ({
                    ...current,
                    [rule.id]: event.target.value,
                }))} placeholder="giá, điều chỉnh giá, giá bán"/>
                  </div>

                  <div>
                    <label className="form-label">Nội dung bot gửi</label>
                    <textarea className="field min-h-[88px]" value={rule.answer} onChange={(event) => updateRule(rule.id, { answer: event.target.value })} placeholder="Nhập câu trả lời dành cho seller..."/>
                  </div>
                </div>
              </div>))}

            {rules.length === 0 && (<EmptyState title="Chưa có câu trả lời mẫu" description="Thêm quy tắc thủ công hoặc nhập quy tắc từ file."/>)}
          </div>)}

        <div className="mt-5 flex justify-end">
          <button type="button" onClick={() => void save()} disabled={saving || loadingRules} className="btn-primary">
            {saving ? (<LoaderCircle size={15} className="animate-spin"/>) : (<Check size={15}/>)}
            Lưu cấu hình bot
          </button>
        </div>
      </section>
    </div>);
}
function SettingsPage({ settings, onRefresh, notify }: {
    settings: any;
    onRefresh: () => void;
    notify: (m: string, t?: "success" | "error" | "info") => void;
}) {
    const [sheetId, setSheetId] = useState(settings?.google_default_sheet_id || "");
    const [range, setRange] = useState("Tasks!A1:Z");
    const [busy, setBusy] = useState(false);
    const [traffic, setTraffic] = useState({
        min_send_interval_ms: Number(settings?.min_send_interval_ms ?? 12000),
        reminder_first_hours_before: Number(settings?.reminder_first_hours_before ?? 24),
        reminder_second_hours_before: Number(settings?.reminder_second_hours_before ?? 2),
        overdue_reminder_hours_after: Number(settings?.overdue_reminder_hours_after ?? 23),
    });
    useEffect(() => setSheetId(settings?.google_default_sheet_id || ""), [settings?.google_default_sheet_id]);
    useEffect(() => setTraffic({ min_send_interval_ms: Number(settings?.min_send_interval_ms ?? 12000), reminder_first_hours_before: Number(settings?.reminder_first_hours_before ?? 24), reminder_second_hours_before: Number(settings?.reminder_second_hours_before ?? 2), overdue_reminder_hours_after: Number(settings?.overdue_reminder_hours_after ?? 23) }), [settings?.min_send_interval_ms, settings?.reminder_first_hours_before, settings?.reminder_second_hours_before, settings?.overdue_reminder_hours_after]);
    const saveTraffic = async () => {
        setBusy(true);
        try { await api.patch("/settings", traffic); notify("Đã lưu cấu hình tốc độ gửi và lịch nhắc."); onRefresh(); }
        catch (error) { notify((error as Error).message, "error"); }
        finally { setBusy(false); }
    };
    const sync = async () => {
        if (!sheetId.trim()) {
            notify("Nhập Google Spreadsheet ID trước.", "error");
            return;
        }
        setBusy(true);
        try {
            const response = await api.post("/integrations/google/sync", { spreadsheet_id: sheetId, range });
            notify(`Đồng bộ xong: ${response.data.imported} task mới, ${response.data.updated} task cập nhật.`);
            onRefresh();
        }
        catch (error) {
            notify((error as Error).message, "error");
        }
        finally {
            setBusy(false);
        }
    };
    return <div className="space-y-5">
    <SectionHeading title="Tích hợp bên ngoài"/>
    <div className="panel p-5">
      <h3 className="text-sm font-bold text-slate-900">Điều tiết gửi tin & lịch nhắc nhiệm vụ</h3>
      <p className="mt-1 text-xs leading-5 text-slate-500">Áp dụng toàn cục cho tất cả tài khoản Zalo. Tin nhắn nhiệm vụ và tin nhắc vẫn nằm trong hàng duyệt, trừ khi bật tự động duyệt nhắc việc ở Automation & Queue.</p>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div><label className="form-label">Khoảng cách tối thiểu giữa hai lần gửi (giây)</label><input className="field" type="number" min={5} max={3600} value={Math.round(traffic.min_send_interval_ms / 1000)} onChange={e => setTraffic(v => ({ ...v, min_send_interval_ms: Number(e.target.value) * 1000 }))}/></div>
        <div><label className="form-label">Nhắc lần 1 trước deadline (giờ)</label><input className="field" type="number" min={1} max={24} value={traffic.reminder_first_hours_before} onChange={e => setTraffic(v => ({ ...v, reminder_first_hours_before: Number(e.target.value) }))}/></div>
        <div><label className="form-label">Nhắc lần 2 trước deadline (giờ)</label><input className="field" type="number" min={1} max={23} value={traffic.reminder_second_hours_before} onChange={e => setTraffic(v => ({ ...v, reminder_second_hours_before: Number(e.target.value) }))}/></div>
        <div><label className="form-label">Nhắc quá hạn sau deadline (giờ)</label><input className="field" type="number" min={1} max={23} value={traffic.overdue_reminder_hours_after} onChange={e => setTraffic(v => ({ ...v, overdue_reminder_hours_after: Number(e.target.value) }))}/></div>
      </div>
      <p className="mt-3 text-[11px] text-slate-500">Mặc định: 12 giây giữa các tin; nhắc trước hạn ở mốc 24 giờ và 2 giờ; nhắc quá hạn ở mốc 23 giờ (trước khi nhiệm vụ tự hủy sau 24 giờ).</p>
      <button className="btn-primary mt-4" onClick={saveTraffic} disabled={busy}>{busy ? <LoaderCircle size={14} className="animate-spin"/> : <Check size={14}/>} Lưu cấu hình gửi tin</button>
    </div>
    <div className="grid gap-5 lg:grid-cols-2">
      <div className="panel p-5">
        <div className="flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-emerald-50 text-emerald-600">
            <FileSpreadsheet size={19}/>
          </div>
          <div>
            <h3 className="text-sm font-bold text-slate-900">Google Sheets</h3>
            <p className="text-[10px] text-slate-400">Import tasks & sync status</p>
          </div>
          <div className="ml-auto">
            <StatusBadge status={settings?.google_configured ? "connected" : "disconnected"}/>
          </div>
        </div>
        <p className="mt-4 text-xs leading-5 text-slate-500">Kết nối bảng tính để nhập danh sách nhiệm vụ và cập nhật trạng thái sau khi xử lý.</p>
        <div className="mt-4 space-y-3">
          <div>
            <label className="form-label">Spreadsheet ID</label>
            <input className="field" value={sheetId} onChange={(event) => setSheetId(event.target.value)} placeholder="ID trong URL Google Sheets"/>
          </div>
          <div>
            <label className="form-label">Range / Tab</label>
            <input className="field" value={range} onChange={(event) => setRange(event.target.value)}/>
          </div>
          <button className="btn-primary w-full" onClick={sync} disabled={busy || !settings?.google_configured}>{busy ? <LoaderCircle size={14} className="animate-spin"/> : <RefreshCw size={14}/>} Đồng bộ Google Sheets</button>{!settings?.google_configured && <p className="text-[10px] text-amber-600">Chưa kết nối Google Sheets.</p>}</div>
      </div>
      <div className="panel p-5">
        <div className="flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-blue-50 text-blue-600">
            <HardDriveUpload size={19}/>
          </div>
          <div>
            <h3 className="text-sm font-bold text-slate-900">Google Drive</h3>
            <p className="text-[10px] text-slate-400">Nơi lưu ảnh minh chứng</p>
          </div>
          <div className="ml-auto">
            <StatusBadge status={settings?.google_configured ? "connected" : "disconnected"}/>
          </div>
        </div>
        <p className="mt-4 text-xs leading-5 text-slate-500">Ảnh minh chứng được lưu theo từng nhiệm vụ. Có thể chỉ định thư mục Drive mặc định hoặc thư mục riêng cho từng task.</p>
        <div className="mt-4 rounded-xl bg-slate-50 p-4">
          <p className="text-xs font-semibold text-slate-700">Quy trình ảnh minh chứng</p>
          <div className="mt-3 space-y-2 text-[11px] text-slate-500">
            <p>1. KAM chọn ảnh chụp màn hình trong chi tiết nhiệm vụ.</p>
            <p>2. Hệ thống lưu bản gốc vào kho ảnh minh chứng.</p>
            <p>3. Ảnh được tải lên đúng thư mục Drive đã cấu hình.</p>
            <p>4. Liên kết ảnh được ghi lại trong nhiệm vụ.</p>
          </div>
        </div>
      </div>
      <div className="panel p-5">
        <div className="flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-violet-50 text-violet-600">
            <Bot size={19}/>
          </div>
          <div>
            <h3 className="text-sm font-bold text-slate-900">Bot phản hồi seller</h3>
            <p className="text-[10px] text-slate-400">Câu trả lời mẫu và nhóm được kích hoạt</p>
          </div>
          <div className="ml-auto">
            <StatusBadge status={settings?.auto_reply_enabled ? "connected" : "disconnected"}/>
          </div>
        </div>
        <p className="mt-4 text-xs leading-5 text-slate-500">Bot sử dụng hướng dẫn và câu trả lời mẫu được cấu hình sẵn. Quản lý quy tắc và nhóm trong mục “Bot phản hồi seller”.</p>
      </div>
    </div>
  </div>;
}
export default App;
