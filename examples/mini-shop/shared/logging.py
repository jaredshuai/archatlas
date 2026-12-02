"""日志工具：统一 logger 命名空间。"""
import logging


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"minishop.{name}")
