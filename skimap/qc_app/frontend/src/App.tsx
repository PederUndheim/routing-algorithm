import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, createUser, fetchUsers, saveRegions, sendOp } from "./api";
import { loadIndex } from "./data";
import { QcView } from "./QcView";
import { RegionPicker } from "./RegionPicker";
import { SaveQueue, type SaveStatus } from "./saveQueue";
import type { CorridorIndex, User } from "./types";

const CODE_KEY = "kvalitet.code";
/** Who this browser is, so the name is picked once. */
const USER_KEY = "kvalitet.user";

const read = (key: string) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
const write = (key: string, value: string | null) => {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    // remembered for this tab only
  }
};

export function App() {
  const [code, setCode] = useState<string | null>(() => read(CODE_KEY));
  const [users, setUsers] = useState<User[] | null>(null);
  const [userId, setUserId] = useState<string | null>(() => read(USER_KEY));
  const [index, setIndex] = useState<CorridorIndex | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<SaveStatus>({ kind: "saved" });
  const [attempt, setAttempt] = useState(0);
  const [creating, setCreating] = useState(false);

  // One queue for the life of the page: an op carries its own user.
  const codeRef = useRef(code);
  codeRef.current = code;
  const queue = useMemo(() => new SaveQueue((op) => sendOp(codeRef.current ?? "", op)), []);

  useEffect(() => {
    const unsubscribe = queue.subscribe(setStatus);
    const online = () => queue.flush();
    const leaving = (e: BeforeUnloadEvent) => {
      if (queue.pending.length) e.preventDefault();
    };
    window.addEventListener("online", online);
    window.addEventListener("beforeunload", leaving);
    queue.flush();
    return () => {
      unsubscribe();
      window.removeEventListener("online", online);
      window.removeEventListener("beforeunload", leaving);
    };
  }, [queue]);

  useEffect(() => {
    loadIndex().then(setIndex, (e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    if (!code) return;
    setError(null);
    fetchUsers(code).then(
      (list) => {
        setUsers(list);
        queue.flush();
      },
      (e: Error) => {
        if (e instanceof ApiError && e.status === 401) {
          write(CODE_KEY, null);
          setCode(null);
          setError("Feil tilgangskode");
        } else {
          setError(`Får ikke kontakt med serveren (${e.message})`);
        }
      });
  }, [code, attempt, queue]);

  const pickUser = (id: string | null) => {
    write(USER_KEY, id);
    setUserId(id);
    setCreating(false);
  };
  const replaceUser = (user: User) =>
    setUsers((list) => (list ?? []).some((u) => u.id === user.id)
      ? (list ?? []).map((u) => (u.id === user.id ? user : u))
      : [...(list ?? []), user]);

  if (!code || (!users && error)) {
    return <Login error={error} onCode={(c) => { write(CODE_KEY, c); setCode(c); }}
                  retry={code ? () => setAttempt((n) => n + 1) : undefined} />;
  }
  if (!users || !index) {
    return <div className="center-screen">{error ?? "Laster …"}</div>;
  }

  const user = users.find((u) => u.id === userId);
  if (creating) {
    return <NewUser code={code} index={index} onCancel={() => setCreating(false)}
                    onCreated={(u) => { replaceUser(u); pickUser(u.id); }} />;
  }
  if (!user) {
    return <UserList users={users} onPick={pickUser} onNew={() => setCreating(true)}
                     onLogout={() => { write(CODE_KEY, null); setCode(null); setUsers(null); }} />;
  }
  if (!user.regions.length) {
    // The test user, the first time: it has no regions until it picks some.
    return (
      <div className="center-screen">
        <h1>Hei, {user.name}</h1>
        <RegionStep code={code} index={index} user={user} onSaved={replaceUser} onCancel={() => pickUser(null)} />
      </div>
    );
  }
  return <QcView key={user.id} code={code} user={user} index={index} queue={queue} status={status}
                 onUser={replaceUser} onLeave={() => pickUser(null)} />;
}

function Login({ error, onCode, retry }: { error: string | null; onCode: (c: string) => void; retry?: () => void }) {
  const [value, setValue] = useState("");
  return (
    <div className="center-screen">
      <h1>Kvalitetssjekk av korridorer</h1>
      <form className="login" onSubmit={(e) => { e.preventDefault(); if (value.trim()) onCode(value.trim()); }}>
        <input autoFocus type="password" placeholder="Tilgangskode" value={value}
               onChange={(e) => setValue(e.target.value)} />
        <button className="primary-btn" type="submit">Logg inn</button>
      </form>
      {error && <p className="error">{error}</p>}
      {retry && <button className="link" onClick={retry}>Prøv igjen</button>}
    </div>
  );
}

const initials = (name: string) => name.split(" ").filter(Boolean).slice(0, 2).map((p) => p[0]).join("").toUpperCase();

export const Avatar = ({ user, size }: { user: Pick<User, "name">; size: number }) => (
  <span className="avatar" style={{ width: size, height: size, fontSize: size * 0.38 }}>{initials(user.name)}</span>
);

function UserList({ users, onPick, onNew, onLogout }: {
  users: User[]; onPick: (id: string) => void; onNew: () => void; onLogout: () => void;
}) {
  const real = users.filter((u) => !u.test);
  const test = users.find((u) => u.test);
  return (
    <div className="center-screen">
      <h1>Kvalitetssjekk av korridorer</h1>
      <p className="lead intro">
        Se gjennom skredkorridorene i områdene du kjenner godt. Gi gjerne en tilbakemelding der du mener
        KAST-klassen er feil, eller noe annet bør endres – resten kan du bare se på.
      </p>
      <button className="primary-btn new-user" onClick={onNew}>Ny bruker</button>
      {real.length > 0 && <p className="lead small">… eller velg navnet ditt:</p>}
      <div className="user-grid">
        {real.map((u) => (
          <button key={u.id} className="user-btn" onClick={() => onPick(u.id)}>
            <Avatar user={u} size={40} />
            <span className="user-btn-name">{u.name}</span>
          </button>
        ))}
        {test && <button className="user-btn test" onClick={() => onPick(test.id)}>Test</button>}
      </div>
      <button className="link" onClick={onLogout}>Logg ut</button>
    </div>
  );
}

function NewUser({ code, index, onCreated, onCancel }: {
  code: string; index: CorridorIndex; onCreated: (u: User) => void; onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [regions, setRegions] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!name.trim()) return setError("Skriv inn navnet ditt");
    if (!regions.length) return setError("Velg minst én region");
    setBusy(true);
    setError(null);
    try {
      onCreated(await createUser(code, name.trim(), regions));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="center-screen">
      <form className="new-user-form" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <label className="ask">
          <span>Hva heter du?</span>
          <input autoFocus value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
        </label>
        <div className="ask">
          <span>Hvilke regioner vil du se på?</span>
          <RegionPicker index={index.corridors} chosen={regions} onChange={setRegions} />
        </div>
        {error && <p className="error">{error}</p>}
        <div className="form-buttons">
          <button type="button" className="link" onClick={onCancel}>Avbryt</button>
          <button className="primary-btn" type="submit" disabled={busy}>{busy ? "Lagrer …" : "Start"}</button>
        </div>
      </form>
    </div>
  );
}

/** Choose regions for a user that has none yet (only ever the test user). */
function RegionStep({ code, index, user, onSaved, onCancel }: {
  code: string; index: CorridorIndex; user: User; onSaved: (u: User) => void; onCancel: () => void;
}) {
  const [regions, setRegions] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  return (
    <form className="new-user-form" onSubmit={(e) => {
      e.preventDefault();
      if (!regions.length) return setError("Velg minst én region");
      saveRegions(code, user.id, regions).then(onSaved, (err: Error) => setError(err.message));
    }}>
      <div className="ask">
        <span>Hvilke regioner vil du se på?</span>
        <RegionPicker index={index.corridors} chosen={regions} onChange={setRegions} />
      </div>
      {error && <p className="error">{error}</p>}
      <div className="form-buttons">
        <button type="button" className="link" onClick={onCancel}>Tilbake</button>
        <button className="primary-btn" type="submit">Start</button>
      </div>
    </form>
  );
}
