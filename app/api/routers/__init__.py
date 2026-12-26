"""FastAPI router registration."""

from fastapi import APIRouter

from app.api.routers.auth import router as auth_router
from app.api.routers.admin_billing_settings import router as admin_billing_settings_router
from app.api.routers.admin_billing_plans import router as admin_billing_plans_router
from app.api.routers.admin_billing_orders import router as admin_billing_orders_router
from app.api.routers.admin_billing_revenue import router as admin_billing_revenue_router
from app.api.routers.admin_billing_incidents import router as admin_billing_incidents_router
from app.api.routers.admin_billing_coupon_templates import router as admin_billing_coupon_templates_router
from app.api.routers.admin_billing_coupons import router as admin_billing_coupons_router
from app.api.routers.admin_billing_redemption import router as admin_billing_redemption_router
from app.api.routers.admin_agreements import router as admin_agreements_router
from app.api.routers.admin_certificates import router as admin_certificates_router
from app.api.routers.admin_global_defaults import router as admin_global_defaults_router
from app.api.routers.admin_hosts import router as admin_hosts_router
from app.api.routers.admin_hosts_allocations import router as admin_hosts_allocations_router
from app.api.routers.admin_hosts_wings import router as admin_hosts_wings_router
from app.api.routers.admin_hosts_tunnel import router as admin_hosts_tunnel_router
from app.api.routers.admin_llm_settings import router as admin_llm_settings_router
from app.api.routers.admin_nests_eggs import router as admin_nests_eggs_router
from app.api.routers.admin_nodes_locations import router as admin_nodes_locations_router
from app.api.routers.admin_server_detail import router as admin_server_detail_router
from app.api.routers.admin_server_llm import router as admin_server_llm_router
from app.api.routers.billing_webhook import router as billing_webhook_router
from app.api.routers.redemption_webhook import router as redemption_webhook_router
from app.api.routers.email_templates import router as email_templates_router
from app.api.routers.integrations import router as integrations_router
from app.api.routers.logs import router as logs_router
from app.api.routers.monitoring import router as monitoring_router
from app.api.routers.public import router as public_router
from app.api.routers.public_agreements import router as public_agreements_router
from app.api.routers.resources import router as resources_router
from app.api.routers.servers import router as servers_router
from app.api.routers.settings import router as settings_router
from app.api.routers.system import router as system_router
from app.api.routers.user_account import router as user_account_router
from app.api.routers.user_billing import router as user_billing_router
from app.api.routers.user_billing_invoices import router as user_billing_invoices_router
from app.api.routers.user_billing_plans import router as user_billing_plans_router
from app.api.routers.user_coupons import router as user_coupons_router
from app.api.routers.user_redemption import router as user_redemption_router
from app.api.routers.user_invite import router as user_invite_router
from app.api.routers.user_files import router as user_files_router
from app.api.routers.user_servers import router as user_servers_router
from app.api.routers.user_servers_tunnel import router as user_servers_tunnel_router
from app.api.routers.users import router as users_router
from app.api.routers.support import router as support_router
from app.api.routers.notification_center import router as notification_center_router
from app.api.routers.miniprogram import router as miniprogram_router
from app.api.routers.wings_remote import router as wings_remote_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(admin_billing_settings_router)
api_router.include_router(admin_billing_plans_router)
api_router.include_router(admin_billing_orders_router)
api_router.include_router(admin_billing_revenue_router)
api_router.include_router(admin_billing_incidents_router)
api_router.include_router(admin_billing_coupon_templates_router)
api_router.include_router(admin_billing_coupons_router)
api_router.include_router(admin_billing_redemption_router)
api_router.include_router(admin_agreements_router)
api_router.include_router(admin_certificates_router)
api_router.include_router(admin_global_defaults_router)
api_router.include_router(admin_hosts_router)
api_router.include_router(admin_hosts_allocations_router)
api_router.include_router(admin_hosts_wings_router)
api_router.include_router(admin_hosts_tunnel_router)
api_router.include_router(admin_llm_settings_router)
api_router.include_router(admin_nests_eggs_router)
api_router.include_router(admin_nodes_locations_router)
api_router.include_router(admin_server_detail_router)
api_router.include_router(admin_server_llm_router)
api_router.include_router(billing_webhook_router)
api_router.include_router(redemption_webhook_router)
api_router.include_router(email_templates_router)
api_router.include_router(integrations_router)
api_router.include_router(logs_router)
api_router.include_router(monitoring_router)
api_router.include_router(public_router)
api_router.include_router(public_agreements_router)
api_router.include_router(resources_router)
api_router.include_router(servers_router)
api_router.include_router(settings_router)
api_router.include_router(system_router)
api_router.include_router(user_account_router)
api_router.include_router(user_billing_router)
api_router.include_router(user_billing_invoices_router)
api_router.include_router(user_billing_plans_router)
api_router.include_router(user_coupons_router)
api_router.include_router(user_redemption_router)
api_router.include_router(user_invite_router)
api_router.include_router(user_files_router)
api_router.include_router(user_servers_router)
api_router.include_router(user_servers_tunnel_router)
api_router.include_router(users_router)
api_router.include_router(support_router)
api_router.include_router(notification_center_router)
api_router.include_router(miniprogram_router)
api_router.include_router(wings_remote_router)

__all__ = ["api_router"]
