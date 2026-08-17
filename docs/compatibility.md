# App Server compatibility

Codex App Server schemas have changed across CLI versions, and spelling is method-specific. In
installed CLI 0.147.0, `turn/start.sandboxPolicy.type` uses `readOnly`, while
`thread/start.sandbox` uses `read-only`. Do not infer one field's enum from another field.

Codex Session View treats this as a protocol capability difference:

1. Use a separate validated schema adapter for each RPC method.
2. Retry only schema-rejection failures with the alternate policy.
3. Never retry approval, authentication, model, or execution failures as schema differences.
4. Record selected dialect in diagnostics.
5. Cover both dialects with contract fixtures.
