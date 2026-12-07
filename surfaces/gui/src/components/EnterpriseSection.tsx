import { useEffect, useState } from "react";
import {
  enterpriseLogin,
  enterpriseLogout,
  getEnterpriseStatus,
  setEnterpriseConfig,
  syncEnterpriseSkills,
  type EnterpriseStatus,
} from "../api";
import { PanelHead } from "./IntegrationsView";

const CARD = "rounded-xl2 border border-line bg-panel";
const FIELD_LABEL = "text-ui font-medium text-ink";
const FIELD_HELP = "text-meta text-muted leading-relaxed";
const INPUT =
  "w-full min-w-0 px-3 py-2 rounded-lg border border-line bg-paper text-ui text-ink outline-none focus:border-accent";
const BTN_ACCENT =
  "text-ui px-3 py-2 rounded-lg bg-accent text-white shrink-0 disabled:opacity-40";
const BTN_BORDERED =
  "text-ui px-3 py-2 rounded-lg border border-line bg-paper hover:border-lineStrong shrink-0 disabled:opacity-40";

function splitUrl(value: string): { scheme: string; host: string; port: string; path: string } {
  try {
    const url = new URL(value);
    return {
      scheme: url.protocol.replace(":", "") || "http",
      host: url.hostname,
      port: url.port || (url.protocol === "https:" ? "443" : "80"),
      path: url.pathname === "/" ? "" : url.pathname,
    };
  } catch {
    return { scheme: "http", host: "", port: "", path: "" };
  }
}

function when(seconds?: number | null): string {
  if (!seconds) return "尚未同步";
  const date = new Date(seconds * 1000);
  if (Number.isNaN(date.getTime())) return "尚未同步";
  return date.toLocaleString();
}

export function EnterpriseSection() {
  const [status, setStatus] = useState<EnterpriseStatus | null>(null);
  const [scheme, setScheme] = useState("http");
  const [host, setHost] = useState("127.0.0.1");
  const [port, setPort] = useState("8787");
  const [path, setPath] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const applyStatus = (next: EnterpriseStatus) => {
    setStatus(next);
    if (next?.base_url) {
      const parts = splitUrl(next.base_url);
      if (parts.host) {
        setScheme(parts.scheme);
        setHost(parts.host);
        setPort(parts.port);
        setPath(parts.path);
      }
    }
  };

  useEffect(() => {
    getEnterpriseStatus().then(applyStatus).catch((e) => setError(String(e)));
  }, []);

  const baseUrl = `${scheme}://${host.trim()}${port.trim() ? `:${port.trim()}` : ""}${path.trim()}`;

  const saveConfig = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await setEnterpriseConfig(baseUrl);
      if (next.ok === false) {
        setError(next.error || "无法连接后端。");
        return;
      }
      applyStatus(next);
      if (next.reachable === false) {
        setError(next.error || "地址已保存，但后端当前不可达。");
      } else {
        setNotice("地址已保存，后端连接正常。");
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const login = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await enterpriseLogin(username.trim(), password);
      if (next.ok === false) {
        setError(next.error || "登录失败。");
      } else {
        applyStatus(next);
        setPassword("");
        setNotice(
          next.catalog_error
            ? `登录成功，但技能目录加载失败：${next.catalog_error}`
            : "登录成功，技能目录已加载。请到 设置 → 技能 → 添加技能 → 企业技能库 选择需要的技能下载。",
        );
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const logout = async () => {
    setBusy(true);
    setError("");
    try {
      const next = await enterpriseLogout();
      if (next.ok === false) {
        setError(next.error || "退出登录失败。");
      } else {
        applyStatus(next);
        setNotice("已退出企业账号。本地技能不受影响。");
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const syncNow = async () => {
    setBusy(true);
    setError("");
    try {
      const next = await syncEnterpriseSkills();
      if (next.ok === false) {
        setError(next.error || "刷新目录失败。");
      } else {
        applyStatus(next);
        setNotice(
          `技能目录已刷新：${next.sync?.available_count ?? 0} 个可用，` +
            `已安装 ${next.sync?.skill_count ?? 0} 个。`,
        );
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const loggedIn = !!status?.logged_in;
  const user = status?.user;
  const sync = status?.sync;

  return (
    <section>
      <PanelHead
        title="企业账号"
        sub="登录公司后端，同步管理员统一上传的技能。桌面端其他功能无需登录即可使用。"
      />

      <div className={CARD + " p-4 mb-4"}>
        <div className={FIELD_LABEL}>后端地址</div>
        <div className={FIELD_HELP + " mt-1 mb-3"}>
          填写后端服务器的地址和端口。本机测试通常是 127.0.0.1 + 8787；正式部署请使用 https。
        </div>
        <div className="grid grid-cols-[100px_1fr_110px_1fr] gap-2 items-center">
          <select
            className={INPUT}
            value={scheme}
            onChange={(e) => setScheme(e.target.value)}
            aria-label="协议"
          >
            <option value="http">http</option>
            <option value="https">https</option>
          </select>
          <input
            className={INPUT}
            value={host}
            onChange={(e) => setHost(e.target.value)}
            placeholder="127.0.0.1 或 backend.example.com"
            aria-label="地址"
          />
          <input
            className={INPUT}
            value={port}
            onChange={(e) => setPort(e.target.value.replace(/[^0-9]/g, ""))}
            placeholder="8787"
            aria-label="端口"
          />
          <input
            className={INPUT}
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="/path（可选）"
            aria-label="路径"
          />
        </div>
        <div className="mt-3 flex items-center gap-3">
          <button className={BTN_ACCENT} onClick={() => void saveConfig()} disabled={busy || !host.trim()}>
            {busy ? "连接中…" : "保存并连接"}
          </button>
          <span className={FIELD_HELP}>
            {status?.configured
              ? status.reachable === false
                ? "已保存，但后端不可达"
                : "已配置"
              : "尚未配置"}
          </span>
        </div>
      </div>

      {status?.configured ? (
        loggedIn ? (
          <div className={CARD + " p-4 mb-4"}>
            <div className="flex items-center gap-3">
              <span className="w-9 h-9 rounded-full bg-accentSoft text-accent grid place-items-center text-ui font-semibold">
                {(user?.display_name || user?.username || "?").slice(0, 1).toUpperCase()}
              </span>
              <div className="min-w-0">
                <div className="text-ui text-ink font-medium truncate">
                  {user?.display_name || user?.username}
                  <span className="ml-2 text-label text-muted">@{user?.username}</span>
                </div>
                <div className="text-meta text-muted">
                  {user?.role === "admin" ? "管理员" : "员工"} · 已安装{" "}
                  {sync?.skill_count ?? 0} 个 · 目录 {sync?.available_count ?? 0} 个
                </div>
              </div>
              <div className="ml-auto flex items-center gap-2">
                <button className={BTN_BORDERED} onClick={() => void syncNow()} disabled={busy}>
                  {busy ? "刷新中…" : "刷新技能目录"}
                </button>
                <button className={BTN_BORDERED} onClick={() => void logout()} disabled={busy}>
                  退出登录
                </button>
              </div>
            </div>
            <div className={FIELD_HELP + " mt-3"}>
              最近刷新目录：{when(sync?.last_sync)}。技能不会自动下载，请在「添加技能 →
              企业技能库」中选择。
            </div>
          </div>
        ) : (
          <div className={CARD + " p-4 mb-4"}>
            <div className={FIELD_LABEL}>登录企业账号</div>
            <div className={FIELD_HELP + " mt-1 mb-3"}>
              账号由管理员创建。登录只影响企业技能库；桌面端其他功能和本地技能不需要登录。
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                className={INPUT}
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="用户名"
                autoComplete="username"
              />
              <input
                className={INPUT}
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="密码"
                autoComplete="current-password"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && username.trim() && password) void login();
                }}
              />
            </div>
            <button
              className={BTN_ACCENT + " mt-3"}
              onClick={() => void login()}
              disabled={busy || !username.trim() || !password}
            >
              {busy ? "登录中…" : "登录并加载技能目录"}
            </button>
          </div>
        )
      ) : (
        <div className={CARD + " p-4 text-ui text-muted"}>
          配置后端地址后即可登录并同步管理员上传的技能。
        </div>
      )}

      {error ? <div className="text-ui text-danger mt-3 whitespace-pre-wrap">{error}</div> : null}
      {notice ? <div className="text-ui text-muted mt-3">{notice}</div> : null}

      <div className={FIELD_HELP + " mt-4 space-y-1"}>
        <p>· 企业技能不会自动下载；在「设置 → 技能 → 添加技能 → 企业技能库」中选择。</p>
        <p>· 已下载的企业技能会像本地技能一样保留；管理员下架后会在刷新目录时移除。</p>
        <p>· 员工不能编辑企业技能，但可以在企业技能库中卸载；账号被禁用后会立即删除本地副本。</p>
        <p>· 同名时企业技能优先；自己的同名本地技能会显示为“被企业技能覆盖”。</p>
      </div>
    </section>
  );
}
