from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ProxyConfig:
    enabled: bool = False
    protocol: str = "http"
    host: str = ""
    port: int = 8080
    username: str = ""
    password: str = ""

    def url(self) -> Optional[str]:
        if not self.enabled or not self.host:
            return None
        auth = f"{self.username}:{self.password}@" if self.username else ""
        return f"{self.protocol}://{auth}{self.host}:{self.port}"
