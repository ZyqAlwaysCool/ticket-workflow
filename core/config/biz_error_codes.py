"""Business-level error codes."""

TRAVEL_ERROR_TASK_NOT_FOUND = 10001

def get_biz_error_message(code: int) -> str:
    error_messages = {
        TRAVEL_ERROR_TASK_NOT_FOUND: "task not found",
    }
    return error_messages.get(code, "unknown error")
