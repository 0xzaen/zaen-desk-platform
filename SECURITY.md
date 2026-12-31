# Security

Zaen Desk stores users' Kalshi and Polymarket US API keys so the platform can
place orders on the user's own venue account. The platform never holds funds,
never takes deposits, and never offers withdrawals.

## Key handling

- Keys are envelope-encrypted at rest. Each secret has its own AES-256-GCM data
  key. The data key is wrapped by a master key behind a KMS-style interface
  (`zaen_desk.kms`). Local development uses `LocalKms`. Staging and production
  set `KMS_KEY_ID` and use `AwsKms`, which calls AWS KMS Encrypt/Decrypt. The
  customer-managed key never leaves KMS.
- Ciphertext is bound to `user_id`, venue, and connection id as AES-GCM
  authenticated data. A blob copied onto another user's row will not decrypt.
- Only the order worker decrypts (`decrypt_for_order_worker`, caller
  `order_worker`). The web API stores, lists fingerprints, rotates, and deletes.
- Plaintext keys are never written to logs, audit payloads, chat history, or
  URLs. `zaen_desk.core.redaction` strips PEM blocks, Kalshi and Polymarket US
  signing headers, and named secrets.
- The API returns a fingerprint (hash prefix and last four characters), never
  the key.
- Users can rotate or delete a key. Deleting a key stops that user's live
  automations that used it.
- Every decrypt is audited with a reason.

Set `KMS_MASTER_KEY` to a base64-encoded 32-byte value for local runs. Do not
commit it. The docker compose file ships a well-known local-only key so
`docker compose up` works. Staging uses the AWS KMS key created by SST, not
`KMS_MASTER_KEY`.

## Isolation

Every user-owned table carries `user_id`. Queries filter on the signed-in user.
Tests assert that one user cannot read another's strategies, keys, runs,
positions, or audit log.

## Live trading

`LIVE_TRADING_ENABLED` defaults to false. Members cannot send live orders until
that flag is on, the user has approved the exact strategy version, caps and a
daily loss stop are set, data is fresh, and the kill switch is off.

## Reporting

Email the maintainers with a description of the issue. Do not include live keys
or session tokens in the report.
