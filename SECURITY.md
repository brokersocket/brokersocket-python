# Security

Please report a vulnerability in this SDK privately to
[security@brokersocket.com](mailto:security@brokersocket.com), not in a public issue. Say what you found
and how to reproduce it. We will answer within two working days.

Never put an API key, an account id that isn't the docs' example, or anything from your account
in an issue, a pull request or a test. If a key may have leaked, roll it on the dashboard's
**API key** page straight away. If a webhook's signing secret may have leaked, rotate it on the
dashboard's **Webhooks** page (or with `client.webhooks.rotate_secret(webhook)`) and deploy the new
one within the 24 hours the old one keeps signing.
