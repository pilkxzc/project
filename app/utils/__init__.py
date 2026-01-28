"""
Утиліти системи автоматизації YouTube Shorts.
"""

from app.utils.ffmpeg import (
    get_video_duration,
    get_video_dimensions,
    get_video_info,
    extract_frame,
    check_ffmpeg_available,
    check_ffprobe_available,
)

from app.utils.retry import (
    retry,
    retry_async,
    RetryError,
    CircuitBreaker,
)

from app.utils.networking import (
    check_internet_connection,
    get_external_ip,
    resolve_hostname,
    parse_proxy_url,
    build_proxy_url,
    measure_latency,
    RateLimiter,
    tiktok_limiter,
    youtube_limiter,
)

__all__ = [
    # ffmpeg
    "get_video_duration",
    "get_video_dimensions",
    "get_video_info",
    "extract_frame",
    "check_ffmpeg_available",
    "check_ffprobe_available",
    # retry
    "retry",
    "retry_async",
    "RetryError",
    "CircuitBreaker",
    # networking
    "check_internet_connection",
    "get_external_ip",
    "resolve_hostname",
    "parse_proxy_url",
    "build_proxy_url",
    "measure_latency",
    "RateLimiter",
    "tiktok_limiter",
    "youtube_limiter",
]
