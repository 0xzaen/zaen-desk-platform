import { useEffect, useState } from "react";
import { api, getToken, setToken } from "./api.js";

const PAGES = [
  ["desk", "Desk"],
  ["chat", "Agent"],
  ["strategies", "Strategies"],
  ["runs", "Runs"],
  ["positions", "Positions"],
  ["audit", "Audit"],
  ["keys", "Keys"],
];

export default function App() {
  const [token, setTok] = useState(getToken());
  const [page, setPage] = useState("desk");
  const [me, setMe] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!token) return;
    api("/v1/me")
      .then(setMe)
      .catch(() => {
        setToken("");
        setTok("");
      });
  }, [token]);

  if (!token) {
    return <Auth onAuth={(t) => { setToken(t); setTok(t); }} />;
  }

  return (
    <div className="shell">
      <nav>
        <h1>Zaen Desk</h1>
        {PAGES.map(([id, label]) => (
          <button key={id} className={page === id ? "active" : ""} onClick={() => setPage(id)}>
            {label}
          </button>
        ))}
        <button
          onClick={() => {
            setToken("");
            setTok("");
          }}
        >
          Sign out
        </button>
      </nav>
      <main>
        <div className="banner">
          Live trading is off until a legal review. Paper and backtests use your confirmed specs.
          Funds stay in your Kalshi or Polymarket US account.
        </div>
        {error && <p className="warn">{error}</p>}
        {page === "desk" && <Desk me={me} onError={setError} />}
        {page === "chat" && <Chat onError={setError} />}
        {page === "strategies" && <Strategies onError={setError} />}
        {page === "runs" && <Runs onError={setError} />}
        {page === "positions" && <Positions onError={setError} />}
        {page === "audit" && <Audit onError={setError} />}
        {page === "keys" && <Keys onError={setError} />}
      </main>
    </div>
  );
}

function Auth({ onAuth }) {
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  async function submit(e) {
    e.preventDefault();
    setError("");
    try {
      const path = mode === "login" ? "/v1/auth/login" : "/v1/auth/signup";
      const data = await api(path, { method: "POST", body: { email, password } });
      onAuth(data.token);
    } catch (err) {
      setError(err.message);
    }
  }
  return (
    <form className="auth panel" onSubmit={submit}>
      <h1>Zaen Desk</h1>
      <p className="muted">Kalshi and Polymarket US strategies, with your own keys.</p>
      <p>
        <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" />
      </p>
      <p>
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="Password"
        />
      </p>
      {error && <p className="warn">{error}</p>}
      <div className="row">
        <button className="primary" type="submit">
          {mode === "login" ? "Sign in" : "Create account"}
        </button>
        <button className="ghost" type="button" onClick={() => setMode(mode === "login" ? "signup" : "login")}>
          {mode === "login" ? "Need an account" : "Have an account"}
        </button>
      </div>
    </form>
  );
}

function Desk({ me, onError }) {
  const [pnl, setPnl] = useState(null);
  const [autos, setAutos] = useState([]);
  useEffect(() => {
    Promise.all([api("/v1/pnl"), api("/v1/automations")])
      .then(([p, a]) => {
        setPnl(p);
        setAutos(a);
      })
      .catch((e) => onError(e.message));
  }, [onError]);
  async function kill() {
    try {
      await api("/v1/kill", { method: "POST", body: { engaged: true, reason: "desk stop" } });
      setAutos(await api("/v1/automations"));
    } catch (e) {
      onError(e.message);
    }
  }
  return (
    <>
      <h2>Desk</h2>
      <p className="muted">{me ? me.email : ""}</p>
      <div className="panel">
        <div>Realized P&amp;L {pnl ? pnl.realized_pnl : "—"}</div>
        <div className="muted">Evidence: {pnl ? pnl.evidence : "—"}</div>
      </div>
      <button className="danger" onClick={kill}>
        Stop everything
      </button>
      <h3>Automations</h3>
      <Table
        rows={autos}
        cols={[
          ["id", "Id"],
          ["stage", "Stage"],
          ["status", "Status"],
        ]}
      />
    </>
  );
}

function Chat({ onError }) {
  const [idea, setIdea] = useState("Buy Kalshi KXTEST-YES when below 0.40 and sell above 0.55, 10 contracts");
  const [draft, setDraft] = useState(null);
  async function send() {
    try {
      setDraft(await api("/v1/agent/draft", { method: "POST", body: { idea } }));
    } catch (e) {
      onError(e.message);
    }
  }
  async function confirm() {
    try {
      await api("/v1/strategies/confirm", { method: "POST", body: { version_id: draft.version_id } });
      setDraft({ ...draft, confirmed: true });
    } catch (e) {
      onError(e.message);
    }
  }
  return (
    <>
      <h2>Agent</h2>
      <p className="muted">Describe a strategy. Confirm the spec in plain words before a backtest.</p>
      <textarea value={idea} onChange={(e) => setIdea(e.target.value)} />
      <p>
        <button className="primary" onClick={send}>
          Draft spec
        </button>
      </p>
      {draft && (
        <div className="panel">
          <p>{draft.plain_words}</p>
          {!draft.confirmed && (
            <button className="primary" onClick={confirm}>
              Confirm spec
            </button>
          )}
          {draft.confirmed && <p className="ok">Confirmed. Open Strategies to backtest.</p>}
        </div>
      )}
    </>
  );
}

function Strategies({ onError }) {
  const [rows, setRows] = useState([]);
  async function load() {
    try {
      setRows(await api("/v1/strategies"));
    } catch (e) {
      onError(e.message);
    }
  }
  useEffect(() => {
    load();
  }, []);
  async function backtest(id) {
    try {
      await api(`/v1/versions/${id}/backtest`, { method: "POST" });
      await load();
    } catch (e) {
      onError(e.message);
    }
  }
  async function paper(id) {
    try {
      await api(`/v1/versions/${id}/paper`, { method: "POST" });
    } catch (e) {
      onError(e.message);
    }
  }
  return (
    <>
      <h2>Strategies</h2>
      {rows.map((s) => (
        <div className="panel" key={s.id}>
          <strong>{s.name}</strong>
          {s.versions.map((v) => (
            <div key={v.id} style={{ marginTop: 8 }}>
              <div className="muted">
                {v.state} {v.confirmed ? "confirmed" : "awaiting confirmation"}
              </div>
              <p>{v.plain_words}</p>
              <div className="row">
                <button className="ghost" disabled={!v.confirmed} onClick={() => backtest(v.id)}>
                  Backtest
                </button>
                <button className="ghost" disabled={!v.confirmed} onClick={() => paper(v.id)}>
                  Paper
                </button>
              </div>
            </div>
          ))}
        </div>
      ))}
    </>
  );
}

function Runs({ onError }) {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    api("/v1/runs").then(setRows).catch((e) => onError(e.message));
  }, [onError]);
  return (
    <>
      <h2>Runs</h2>
      {rows.map((r) => (
        <div className="panel" key={r.id}>
          <div>
            {r.kind} · try {r.try_number} · {r.status}
          </div>
          {r.warnings?.length > 0 && (
            <ul>
              {r.warnings.map((w) => (
                <li key={w} className="warn">
                  {w}
                </li>
              ))}
            </ul>
          )}
          <pre className="muted">{JSON.stringify(r.result, null, 2)}</pre>
        </div>
      ))}
    </>
  );
}

function Positions({ onError }) {
  const [rows, setRows] = useState([]);
  const [pnl, setPnl] = useState(null);
  useEffect(() => {
    Promise.all([api("/v1/positions"), api("/v1/pnl")])
      .then(([p, n]) => {
        setRows(p);
        setPnl(n);
      })
      .catch((e) => onError(e.message));
  }, [onError]);
  return (
    <>
      <h2>Positions and P&amp;L</h2>
      {pnl && (
        <div className="panel">
          Realized {pnl.realized_pnl} · fills {pnl.fills} · {pnl.evidence}
          {(pnl.reconciliations || []).map((r) => (
            <div key={r.account_id} className="muted">
              {r.account_id}: {r.status} {r.detail}
            </div>
          ))}
        </div>
      )}
      <Table
        rows={rows}
        cols={[
          ["instrument", "Instrument"],
          ["qty", "Qty"],
          ["avg_price", "Avg"],
          ["realized_pnl", "P&L"],
          ["book", "Book"],
        ]}
      />
    </>
  );
}

function Audit({ onError }) {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    api("/v1/audit").then(setRows).catch((e) => onError(e.message));
  }, [onError]);
  return (
    <>
      <h2>Audit log</h2>
      <Table
        rows={rows}
        cols={[
          ["created_at", "When"],
          ["actor", "Actor"],
          ["action", "Action"],
          ["reason", "Reason"],
        ]}
      />
    </>
  );
}

function Keys({ onError }) {
  const [rows, setRows] = useState([]);
  const [venue, setVenue] = useState("kalshi");
  const [keyId, setKeyId] = useState("");
  const [secret, setSecret] = useState("");
  async function load() {
    setRows(await api("/v1/connections"));
  }
  useEffect(() => {
    load().catch((e) => onError(e.message));
  }, []);
  async function add(e) {
    e.preventDefault();
    try {
      await api("/v1/connections", { method: "POST", body: { venue, key_id: keyId, secret } });
      setKeyId("");
      setSecret("");
      await load();
    } catch (err) {
      onError(err.message);
    }
  }
  async function remove(id) {
    try {
      await api(`/v1/connections/${id}`, { method: "DELETE" });
      await load();
    } catch (err) {
      onError(err.message);
    }
  }
  return (
    <>
      <h2>Venue keys</h2>
      <p className="muted">
        Keys are envelope-encrypted. Only a fingerprint is shown. Polymarket international cannot take a key.
      </p>
      <form className="panel" onSubmit={add}>
        <p>
          <select value={venue} onChange={(e) => setVenue(e.target.value)}>
            <option value="kalshi">Kalshi</option>
            <option value="polymarket_us">Polymarket US</option>
          </select>
        </p>
        <p>
          <input value={keyId} onChange={(e) => setKeyId(e.target.value)} placeholder="Key ID" />
        </p>
        <p>
          <textarea
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
            placeholder="Private key or secret"
          />
        </p>
        <button className="primary" type="submit">
          Store key
        </button>
      </form>
      {rows.map((r) => (
        <div className="panel row" key={r.id}>
          <span>
            {r.venue} · {r.key_id_fingerprint}
          </span>
          <button className="danger" onClick={() => remove(r.id)}>
            Delete
          </button>
        </div>
      ))}
    </>
  );
}

function Table({ rows, cols }) {
  return (
    <table>
      <thead>
        <tr>
          {cols.map(([k, label]) => (
            <th key={k}>{label}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, i) => (
          <tr key={row.id || i}>
            {cols.map(([k]) => (
              <td key={k}>{String(row[k] ?? "")}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
