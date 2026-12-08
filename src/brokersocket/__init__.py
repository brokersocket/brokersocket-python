"""Python client for the Brokersocket API: hosted MetaTrader 4 and 5 (MT4/MT5) accounts.

    from brokersocket import Brokersocket

    client = Brokersocket()  # reads BROKERSOCKET_API_KEY
    acct = client.account("acc_01m6tx3k9f2qw8r7bznd5yvh4c")
    print(acct.get()["balance"])

See https://docs.brokersocket.com for the API itself.
"""

from ._core import new_key
from ._version import __version__
from .aio import AsyncBrokersocket
from .client import Brokersocket
from .errors import (
    AccountUnavailable,
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BillingHold,
    BrokersocketError,
    EngineBusy,
    HistorySyncing,
    InvalidRequest,
    KillSwitchEngaged,
    NoPrice,
    NotFound,
    OutcomeUnknown,
    RangeTooLarge,
    SymbolBusy,
    TerminalError,
    TerminalTimeout,
    TradeNotAccepted,
    Unavailable,
)
from .models import TradeRequest

__all__ = [
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "AccountUnavailable",
    "AsyncBrokersocket",
    "AuthenticationError",
    "BillingHold",
    "Brokersocket",
    "BrokersocketError",
    "EngineBusy",
    "HistorySyncing",
    "InvalidRequest",
    "KillSwitchEngaged",
    "NoPrice",
    "NotFound",
    "OutcomeUnknown",
    "RangeTooLarge",
    "SymbolBusy",
    "TerminalError",
    "TerminalTimeout",
    "TradeNotAccepted",
    "TradeRequest",
    "Unavailable",
    "__version__",
    "new_key",
]
