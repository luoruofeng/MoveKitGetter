"""项目自定义异常。"""


class MoveKitError(Exception):
    """项目内业务异常的基类。"""


class ConfigError(MoveKitError):
    """配置文件缺失或内容不合法。"""


class FetchError(MoveKitError):
    """网络请求或下载失败。"""


class ParseError(MoveKitError):
    """页面结构与预期不符。"""
