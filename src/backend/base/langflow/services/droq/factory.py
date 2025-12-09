"""Factory for DroqService."""

from __future__ import annotations

from typing import TYPE_CHECKING

from typing_extensions import override

from langflow.services.droq.service import DroqService
from langflow.services.factory import ServiceFactory

if TYPE_CHECKING:
    from langflow.services.database.service import DatabaseService
    from lfx.services.settings.service import SettingsService


class DroqServiceFactory(ServiceFactory):
    """Factory for creating DroqService instances."""
    
    def __init__(self) -> None:
        super().__init__(DroqService)
    
    @override
    def create(
        self,
        settings_service: SettingsService,
        database_service: DatabaseService,
    ) -> DroqService:
        """
        Create DroqService instance.
        
        Args:
            settings_service: Settings service instance
            database_service: Database service instance
        
        Returns:
            DroqService instance
        """
        return DroqService(settings_service, database_service)

