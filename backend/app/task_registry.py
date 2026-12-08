"""Extensible task-type registry. Drop plugins into a Python module and set TASK_PLUGIN_MODULES."""
from dataclasses import dataclass
from typing import Callable
import importlib

@dataclass
class TaskDefinition:
    key: str
    label: str
    description: str
    default_priority: str = "normal"
    build_shop_message: Callable[[dict], str] | None = None

REGISTRY: dict[str, TaskDefinition] = {}

def register_task(definition: TaskDefinition):
    REGISTRY[definition.key] = definition
    return definition

def list_task_types():
    return [vars(item) | {"build_shop_message": None} for item in REGISTRY.values()]

def get_task_type(key: str):
    return REGISTRY.get(key, REGISTRY["general"])

def _price_message(data: dict) -> str:
    product = data.get("product_name") or "sản phẩm"
    target = data.get("target_price")
    current = data.get("current_price")
    return (f"Chào shop, bên mình đang kiểm tra giá của {product}. "
            f"Giá hiện tại ghi nhận: {current or 'chưa có dữ liệu'}; giá mục tiêu: {target or 'chưa có dữ liệu'}. "
            "Shop vui lòng kiểm tra và phản hồi khi đã cập nhật giúp mình nhé.")

register_task(TaskDefinition("general", "Công việc chung", "Nhiệm vụ vận hành không thuộc loại cụ thể."))
register_task(TaskDefinition("price_check", "Đối chiếu giá", "Kiểm tra giá sản phẩm giữa sàn và yêu cầu; chờ shop sửa và xác minh lại.", "high", _price_message))
register_task(TaskDefinition("content_update", "Cập nhật nội dung", "Kiểm tra và yêu cầu cập nhật nội dung shop."))
register_task(TaskDefinition("campaign", "Chương trình campaign", "Theo dõi các mốc tham gia hoặc cập nhật campaign."))


def load_plugins(module_list: str = ""):
    """Load comma-separated Python plugin modules from settings."""
    modules = [name.strip() for name in module_list.split(",") if name.strip()]
    for module in modules:
        importlib.import_module(module)
    return modules


def _s2s_message(data: dict) -> str:
    from .services.s2s import build_message  # lazy: keeps the registry free of openpyxl at import
    return build_message(data)

register_task(TaskDefinition("s2s_pricing", "S2S chỉnh giá", "SKU Uncompetitive từ Sheet S2S: nhắc shop chỉnh giá Shopee ≤ TikTok, chụp màn hình xác minh.", "high", _s2s_message))
