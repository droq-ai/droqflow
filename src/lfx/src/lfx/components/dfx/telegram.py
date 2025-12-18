"""DFX Telegram Component - Wrapper for dfx.social.component.telegram.DFXTelegramComponent.

This component acts as a proxy to the DFXTelegramComponent that will run in the droq-social-executor-node.
It inherits from Component and uses the executor node for execution via the registry service.

NOTE: This component requires the droq-social-executor-node service to be deployed and available.
The service will contain the actual Telegram Bot API implementation.
"""

from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import BoolInput, DropdownInput, MessageTextInput, MultilineInput, Output
from lfx.schema.data import Data


class DFXTelegramComponent(Component):
    """Send messages via Telegram Bot API.

    This component executes in the droq-social-executor-node via the registry service.
    It sends messages to Telegram chats using the Telegram Bot API and returns the response.

    REQUIREMENTS:
    - droq-social-executor-node service must be deployed and accessible
    - The service must implement dfx.social.component.telegram.DFXTelegramComponent
    """

    display_name = "DFX Telegram"
    description = "Send messages via Telegram Bot API. Executes in droq-social-executor-node."
    icon = "Telegram"
    name = "DFXTelegram"
    documentation: str = "https://github.com/droq/droq-social-executor-node"

    inputs = [
        MessageTextInput(
            name="bot_token",
            display_name="Bot Token",
            info="Telegram bot token obtained from BotFather.",
            required=True,
        ),
        MessageTextInput(
            name="chat_id",
            display_name="Chat ID",
            info="Target chat ID (numeric ID or @username for channels).",
            required=True,
        ),
        MultilineInput(
            name="message_text",
            display_name="Message Text",
            info="Message content to send (max 4096 characters).",
            required=True,
        ),
        DropdownInput(
            name="parse_mode",
            display_name="Parse Mode",
            info="Formatting mode for the message.",
            options=["Text", "HTML","Markdown", "MarkdownV2"],
            value="Text",
            required=False,
        ),
        BoolInput(
            name="disable_preview",
            display_name="Disable Preview",
            info="Disable link previews in the message.",
            value=False,
        ),
        BoolInput(
            name="silent",
            display_name="Send Silently",
            info="Send message without notification sound.",
            value=False,
        ),
    ]

    outputs = [
        Output(
            display_name="Result",
            name="result",
            types=["Data"],
            method="send_message",
        ),
    ]

    def _serialize_for_executor(self) -> dict[str, Any]:
        """Override serialization to use the actual dfx component module path.

        This ensures the executor node loads the component from dfx.social.component.telegram
        instead of lfx.components.dfx.telegram.
        """
        # Get the base serialization
        serialized = super()._serialize_for_executor()

        # Override with the actual dfx component module path
        serialized["component_class"] = "DFXTelegramComponent"
        serialized["component_module"] = "dfx.social.component.telegram"
        serialized["component_code"] = None  # No code needed - executor loads from module

        return serialized

    def build(self):
        """Return the send_message method for execution."""
        return self.send_message

    def send_message(self) -> Data:
        """Send a message via Telegram Bot API.

        This method will be executed in the droq-social-executor-node via the executor API.
        The backend component.py will automatically route this to the correct executor node
        using the registry service.

        Returns:
            Data: Contains the API response details including message_id, timestamp, etc.
        """
        # This method will never be called locally - it's executed via executor node
        # The Component base class's _get_output_result will route to _execute_via_executor_api
        # which will discover the executor node via registry and execute there

        # Prepare data for validation (though actual execution happens in executor)
        bot_token = str(self.bot_token) if self.bot_token is not None else ""
        chat_id = str(self.chat_id) if self.chat_id is not None else ""
        message_text = str(self.message_text) if self.message_text is not None else ""
        parse_mode = str(self.parse_mode) if self.parse_mode is not None else "Text"
        disable_preview = bool(self.disable_preview) if self.disable_preview is not None else False
        silent = bool(self.silent) if self.silent is not None else False

        # Validate message length
        if len(message_text) > 4096:
            # Truncate message to Telegram's limit
            message_text = message_text[:4096]

        # Convert parse_mode "Text" to None for API
        parse_mode_for_api = None if parse_mode == "Text" else parse_mode

        return Data(
            data={
                "bot_token": bot_token,  # Will be handled securely in executor
                "chat_id": chat_id,
                "message_text": message_text,
                "parse_mode": parse_mode_for_api,
                "disable_web_page_preview": disable_preview,
                "disable_notification": silent,
                "operation": "send_telegram_message",
            }
        )