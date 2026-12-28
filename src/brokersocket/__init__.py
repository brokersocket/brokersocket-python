"""Python client for the Brokersocket API: hosted MetaTrader 4 and 5 (MT4/MT5) and cTrader
accounts, the Trade copier, webhooks, rules, the Journal and Hosted EAs.

    from brokersocket import Brokersocket

    client = Brokersocket()  # reads BROKERSOCKET_API_KEY
    acct = client.account("acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f")
    print(acct.get()["balance"])
    print(client.copiers.list()["copiers"])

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
    Conflict,
    EngineBusy,
    HistorySyncing,
    InvalidRequest,
    KillSwitchEngaged,
    NoPrice,
    NotFound,
    OutcomeUnknown,
    PaymentRequired,
    RangeTooLarge,
    RateLimited,
    ReadOnlyAccount,
    RuleBlocked,
    SymbolBusy,
    TerminalError,
    TerminalTimeout,
    TradeNotAccepted,
    Unavailable,
)
from .models import TradeRequest
from .partners import BrokersocketPartners
from .partners_aio import AsyncBrokersocketPartners

__all__ = [
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "AccountUnavailable",
    "AsyncBrokersocket",
    "AsyncBrokersocketPartners",
    "AuthenticationError",
    "BillingHold",
    "Brokersocket",
    "BrokersocketError",
    "BrokersocketPartners",
    "Conflict",
    "EngineBusy",
    "HistorySyncing",
    "InvalidRequest",
    "KillSwitchEngaged",
    "NoPrice",
    "NotFound",
    "OutcomeUnknown",
    "PaymentRequired",
    "RangeTooLarge",
    "RateLimited",
    "ReadOnlyAccount",
    "RuleBlocked",
    "SymbolBusy",
    "TerminalError",
    "TerminalTimeout",
    "TradeNotAccepted",
    "TradeRequest",
    "Unavailable",
    "__version__",
    "new_key",
]
