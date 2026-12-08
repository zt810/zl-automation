import { CheckCircle2, Clock3, AlertCircle, LoaderCircle, CircleDashed, XCircle, PauseCircle } from "lucide-react";
const map: Record<string, { label: string; cls: string; Icon: any }> = {
  new: { label: "Mới", cls: "bg-slate-100 text-slate-600", Icon: CircleDashed },
  queued: { label: "Đã xếp hàng", cls: "bg-blue-50 text-blue-700", Icon: Clock3 },
  in_progress: { label: "Đang xử lý", cls: "bg-indigo-50 text-indigo-700", Icon: LoaderCircle },
  waiting_shop: { label: "Chờ shop", cls: "bg-amber-50 text-amber-700", Icon: Clock3 },
  needs_check: { label: "Cần xác minh", cls: "bg-violet-50 text-violet-700", Icon: AlertCircle },
  needs_review: { label: "Cần duyệt", cls: "bg-violet-50 text-violet-700", Icon: AlertCircle },
  completed: { label: "Hoàn thành", cls: "bg-emerald-50 text-emerald-700", Icon: CheckCircle2 },
  failed: { label: "Thất bại", cls: "bg-rose-50 text-rose-700", Icon: XCircle },
  overdue: { label: "Quá hạn", cls: "bg-rose-50 text-rose-700", Icon: AlertCircle },
  cancelled: { label: "Đã hủy", cls: "bg-slate-100 text-slate-500", Icon: PauseCircle },
  pending: { label: "Chờ duyệt", cls: "bg-amber-50 text-amber-700", Icon: Clock3 },
  approved: { label: "Đã duyệt", cls: "bg-blue-50 text-blue-700", Icon: CheckCircle2 },
  processing: { label: "Đang gửi", cls: "bg-indigo-50 text-indigo-700", Icon: LoaderCircle },
  sent: { label: "Đã gửi", cls: "bg-emerald-50 text-emerald-700", Icon: CheckCircle2 },
  unknown: { label: "Chưa rõ kết quả", cls: "bg-orange-50 text-orange-700", Icon: AlertCircle },
  disconnected: { label: "Chưa kết nối", cls: "bg-slate-100 text-slate-500", Icon: CircleDashed },
  connecting: { label: "Đang kết nối", cls: "bg-blue-50 text-blue-700", Icon: LoaderCircle },
  connected: { label: "Đã kết nối", cls: "bg-emerald-50 text-emerald-700", Icon: CheckCircle2 },
  error: { label: "Có lỗi", cls: "bg-rose-50 text-rose-700", Icon: AlertCircle },
};
export default function StatusBadge({ status }: { status: string }) {
  const item = map[status] ?? { label: status, cls: "bg-slate-100 text-slate-600", Icon: CircleDashed };
  const Icon = item.Icon;
  return <span className={`badge gap-1.5 whitespace-nowrap ${item.cls}`}><Icon size={12} />{item.label}</span>;
}
