import axios from "axios";
export const api = axios.create({ baseURL: import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000/api", timeout: 20000 });
api.interceptors.response.use((r) => r, (error) => {
  const detail = error?.response?.data?.detail || error?.message || "Không thể kết nối backend";
  return Promise.reject(new Error(String(detail)));
});
export const fmtDate = (value?: string | null) => value ? new Date(value).toLocaleString("vi-VN", { dateStyle: "short", timeStyle: "short" }) : "Chưa đặt";
export const shortDate = (value?: string | null) => value ? new Date(value).toLocaleDateString("vi-VN") : "—";
