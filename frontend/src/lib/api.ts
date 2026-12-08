import axios from "axios";
export const api = axios.create({ baseURL: import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000/api", timeout: 20000 });
api.interceptors.response.use((r) => r, (error) => {
  const detail = error?.response?.data?.detail || error?.message || "Không thể kết nối backend";
  return Promise.reject(new Error(String(detail)));
});
/** The API sends UTC times without an offset (SQLite drops it); read them as UTC, not local time. */
export const apiDate = (value: string) => new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
export const fmtDate = (value?: string | null) => value ? apiDate(value).toLocaleString("vi-VN", { dateStyle: "short", timeStyle: "short" }) : "Chưa đặt";
export const shortDate = (value?: string | null) => value ? apiDate(value).toLocaleDateString("vi-VN") : "—";
