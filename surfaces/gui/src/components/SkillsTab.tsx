import { useRef, useState } from "react";
import { Trans, useTranslation } from "react-i18next";
import {
  createSkill,
  deleteSkill,
  getEnterpriseCatalog,
  installEnterpriseSkill,
  listSkills,
  revealSkill,
  stageSkillUpload,
  confirmSkillUpload,
  uninstallEnterpriseSkill,
  updateSkill,
  type EnterpriseCatalog,
  type EnterpriseCatalogItem,
  type Machine,
  type SkillRow,
  type SkillUploadPreview,
} from "../api";
import { useMachineData } from "../useMachineData";
import { CachedNote, LoadingRow, UnreachableRow } from "./ScopedStatus";
import { Icon } from "./Icon";

// Settings ▸ Skills (SKILLS-SPEC §5/§6) — the management home: the LIST is the page; every
// add-surface appears only when summoned from the single "Add skill" menu (the three doors:
// write form / import / start-a-conversation). Everything a user creates here is GLOBAL —
// "skills are things your worker knows everywhere". Creation-by-AI is a CONVERSATION (the
// menu's third door starts one; the worker proposes via save_skill) — there is no
// in-Settings drafting and no description box: the composer is where you describe it.
// Persona-bundled skills arrive with personas (§10), managed on the persona page, not here.

const CARD = "rounded-xl2 border border-line bg-panel";
const FIELD_LABEL = "text-ui font-medium text-ink";
const INPUT =
  "w-full min-w-0 px-3 py-2 rounded-lg border border-line bg-paper text-ui text-ink outline-none focus:border-accent";
const BTN_ACCENT =
  "text-ui px-3 py-2 rounded-lg bg-accent text-white shrink-0 disabled:opacity-40";
const BTN_BORDERED =
  "text-ui px-3 py-2 rounded-lg border border-line bg-paper hover:border-lineStrong shrink-0";
const BADGE =
  "text-label px-2 py-0.5 rounded-full border border-line bg-paper text-muted shrink-0";

type Editor = {
  mode: "new" | "edit";
  name: string;
  description: string;
  instructions: string;
};

const emptyEditor = (): Editor => ({
  mode: "new",
  name: "",
  description: "",
  instructions: "",
});

async function fileToB64(file: File): Promise<string> {
  // FileReader fallback: File.arrayBuffer is missing in some webviews (and jsdom).
  const buf =
    typeof file.arrayBuffer === "function"
      ? await file.arrayBuffer()
      : await new Promise<ArrayBuffer>((resolve, reject) => {
          const r = new FileReader();
          r.onload = () => resolve(r.result as ArrayBuffer);
          r.onerror = () => reject(r.error);
          r.readAsArrayBuffer(file);
        });
  const bytes = new Uint8Array(buf);
  let bin = "";
  const CHUNK = 0x8000;
  for (let i = 0; i < bytes.length; i += CHUNK) {
    bin += String.fromCharCode(...bytes.subarray(i, i + CHUNK));
  }
  return btoa(bin);
}

export function SkillsTab({
  onCreateSkill,
  onOpenAccount,
  machine,
}: {
  // The doorway (SKILLS-SPEC §5.2): starts a new conversation with the description
  // prefilled in the composer — the worker builds the skill and proposes it via save_skill.
  // With a machine scope, that conversation runs ON the machine.
  onCreateSkill?: (description: string) => void;
  // "去登录/配置" from the enterprise catalog: opens Settings ▸ Account.
  onOpenAccount?: () => void;
  // UX-046 machine scope: manage THIS machine's skills through the proxy.
  machine?: Machine | null;
}) {
  const { t } = useTranslation();
  const mid = machine?.id ?? null;
  const [editor, setEditor] = useState<Editor | null>(null);
  const [upload, setUpload] = useState<SkillUploadPreview | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [armedDelete, setArmedDelete] = useState<string | null>(null);
  // Enterprise catalog: metadata only until the user downloads a chosen skill.
  const [enterpriseOpen, setEnterpriseOpen] = useState(false);
  const [enterpriseCatalog, setEnterpriseCatalog] = useState<EnterpriseCatalog | null>(null);
  const [enterpriseLoading, setEnterpriseLoading] = useState(false);
  const [enterpriseError, setEnterpriseError] = useState("");
  const [enterpriseBusy, setEnterpriseBusy] = useState<string | null>(null);
  const [enterpriseArmed, setEnterpriseArmed] = useState<string | null>(null);
  const [error, setError] = useState("");
  // The state-change callout (SKILLS-SPEC §4.1 #2): name-first so the user knows WHICH
  // skill, and visually distinct so it can't be skimmed past (tester ask 2026-07-27).
  const [notice, setNotice] = useState<{ name: string; text: string; tone: "ok" | "warn" } | null>(
    null,
  );
  const fileInput = useRef<HTMLInputElement>(null);

  // Confirmation copy (SKILLS-SPEC §4.1 #2): name-first, outcome + remedy only, in words a
  // person already owns — now / everywhere / off / start a new one. Never mechanism ("the
  // model will be told…") or engineering timing ("from the next message") — owner-driver
  // review rounds, 2026-07-27. The engine countermands disabled-but-loaded skills silently;
  // the copy promises only the guaranteed part.
  const CONFIRMATION = t("skills.confirmation");
  const OFF_NOTE = t("skills.off_note");
  const DELETE_NOTE = t("skills.delete_note");

  const skills = useMachineData<SkillRow[]>(`skills:${mid ?? "local"}`, () =>
    listSkills(undefined, mid),
  );
  const rows = skills.data ?? [];
  const refresh = skills.refresh;

  const fail = (res: { ok?: boolean; error?: string }) => {
    setNotice(null);
    if (res.ok === false) {
      setError(res.error || t("skills.error_generic"));
      return true;
    }
    setError("");
    return false;
  };

  const loadEnterpriseCatalog = async () => {
    setEnterpriseLoading(true);
    setEnterpriseError("");
    try {
      const res = await getEnterpriseCatalog();
      setEnterpriseCatalog(res);
      if (res.ok === false) {
        setEnterpriseError(res.error || "无法加载企业技能库。");
      }
    } catch (e) {
      setEnterpriseError(String(e));
    } finally {
      setEnterpriseLoading(false);
    }
  };

  const openEnterpriseCatalog = () => {
    if (machine) return; // enterprise library is local to this Mac
    setAddOpen(false);
    setEnterpriseOpen(true);
    setEnterpriseCatalog(null);
    void loadEnterpriseCatalog();
  };

  const installEnterprise = async (item: EnterpriseCatalogItem) => {
    setEnterpriseBusy(item.name);
    setEnterpriseError("");
    try {
      const res = await installEnterpriseSkill(item.name);
      if (res.ok === false) {
        setEnterpriseError(res.error || "下载失败。");
      } else {
        setNotice({
          name: item.display_name || item.name,
          text: "已下载并加入技能库，从下一条消息开始可用。",
          tone: "ok",
        });
        refresh();
        await loadEnterpriseCatalog();
      }
    } catch (e) {
      setEnterpriseError(String(e));
    } finally {
      setEnterpriseBusy(null);
    }
  };

  const removeEnterprise = async (item: EnterpriseCatalogItem) => {
    setEnterpriseBusy(item.name);
    setEnterpriseError("");
    try {
      const res = await uninstallEnterpriseSkill(item.name);
      if (res.ok === false) {
        setEnterpriseError(res.error || "移除失败。");
      } else {
        setNotice({
          name: item.display_name || item.name,
          text: "已从本机移除，管理员技能库中的版本不受影响。",
          tone: "warn",
        });
        refresh();
        await loadEnterpriseCatalog();
      }
    } catch (e) {
      setEnterpriseError(String(e));
    } finally {
      setEnterpriseBusy(null);
    }
  };

  const save = async () => {
    if (!editor) return;
    const res =
      editor.mode === "new"
        ? await createSkill(
            {
              name: editor.name.trim(),
              description: editor.description.trim(),
              instructions: editor.instructions,
            },
            mid,
          )
        : await updateSkill(
            editor.name,
            {
              description: editor.description.trim(),
              instructions: editor.instructions,
            },
            mid,
          );
    if (fail(res)) return;
    setEditor(null);
    if (editor.mode === "new")
      setNotice({ name: editor.name.trim(), text: CONFIRMATION, tone: "ok" });
    refresh();
  };

  const onPickFile = async (file: File | undefined) => {
    if (!file) return;
    const res = await stageSkillUpload(await fileToB64(file), file.name, mid);
    if (fail(res)) return;
    setUpload(res);
  };

  const confirmUpload = async () => {
    if (!upload?.token) return;
    const res = await confirmSkillUpload(upload.token, "global", undefined, mid);
    if (fail(res)) return;
    setUpload(null);
    setNotice({ name: upload.display_name || upload.name || t("skills.fallback_name"), text: CONFIRMATION, tone: "ok" });
    refresh();
  };

  const remove = async (row: SkillRow) => {
    if (armedDelete !== row.name) {
      setArmedDelete(row.name);
      return;
    }
    setArmedDelete(null);
    const res = await deleteSkill(row.name, undefined, mid);
    if (fail(res)) return;
    setNotice({ name: row.name, text: DELETE_NOTE, tone: "warn" });
    refresh();
  };

  return (
    <section>
      <div className="flex items-start justify-between gap-3 mb-4">
        <div>
          <h2 className="text-body font-semibold">{t("settings.tab.skills")}</h2>
          <p className="text-ui text-muted mt-1 leading-relaxed">
            {machine
              ? t("settingsx.skills.machine_subtitle", { name: machine.name })
              : t("skills.subtitle")}
          </p>
        </div>
        {/* One add-action, four doors behind it (SKILLS-SPEC §5): the list is the page. */}
        <div className="relative shrink-0">
          <button
            className={BTN_ACCENT}
            aria-haspopup="menu"
            aria-expanded={addOpen}
            onClick={() => setAddOpen((v) => !v)}
          >
            <span className="inline-flex items-center gap-1.5">
              <Icon name="plus" size={13} /> {t("skills.add_skill")}
            </span>
          </button>
          {addOpen ? (
            <>
              <div className="fixed inset-0 z-10" onClick={() => setAddOpen(false)} />
              <div
                role="menu"
                className="absolute right-0 top-full mt-1.5 w-80 rounded-xl2 border border-line bg-panel shadow-xl z-20 p-1.5"
                onKeyDown={(e) => e.key === "Escape" && setAddOpen(false)}
              >
                {!machine ? (
                  <button
                    role="menuitem"
                    className="w-full text-left px-3 py-2 rounded-lg hover:bg-paper"
                    data-testid="skills-door-enterprise"
                    onClick={openEnterpriseCatalog}
                  >
                    <div className="text-ui font-medium">企业技能库</div>
                    <div className="text-meta text-muted">
                      从管理员上传的技能中选择需要的下载
                    </div>
                  </button>
                ) : null}
                <button
                  role="menuitem"
                  className="w-full text-left px-3 py-2 rounded-lg hover:bg-paper"
                  onClick={() => {
                    setAddOpen(false);
                    setEditor(emptyEditor());
                  }}
                >
                  <div className="text-ui font-medium">{t("skills.door_write")}</div>
                  <div className="text-meta text-muted">{t("skills.door_write_sub")}</div>
                </button>
                <button
                  role="menuitem"
                  className="w-full text-left px-3 py-2 rounded-lg hover:bg-paper"
                  onClick={() => {
                    setAddOpen(false);
                    fileInput.current?.click();
                  }}
                >
                  <div className="text-ui font-medium">{t("skills.door_import")}</div>
                  <div className="text-meta text-muted">{t("skills.door_import_sub")}</div>
                </button>
                <button
                  role="menuitem"
                  className="w-full text-left px-3 py-2 rounded-lg hover:bg-paper disabled:opacity-40"
                  disabled={!onCreateSkill}
                  onClick={() => {
                    setAddOpen(false);
                    onCreateSkill?.("");
                  }}
                >
                  <div className="text-ui font-medium">{t("skills.door_ai")}</div>
                  <div className="text-meta text-muted">{t("skills.door_ai_sub")}</div>
                </button>
              </div>
            </>
          ) : null}
        </div>
      </div>
      <input
        ref={fileInput}
        type="file"
        accept=".zip,.md"
        className="hidden"
        aria-label={t("skills.upload_aria")}
        onChange={(e) => {
          onPickFile(e.target.files?.[0]);
          e.target.value = "";
        }}
      />

      {enterpriseOpen ? (
        <div
          className="fixed inset-0 z-30 bg-black/30 flex items-center justify-center p-6"
          role="dialog"
          aria-modal="true"
          aria-label="企业技能库"
          onClick={() => setEnterpriseOpen(false)}
        >
          <div
            className="w-full max-w-2xl max-h-[80vh] overflow-y-auto rounded-xl2 border border-line bg-panel shadow-2xl p-5"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start gap-3">
              <div className="min-w-0">
                <h3 className="text-body font-semibold">企业技能库</h3>
                <p className="text-meta text-muted mt-1 leading-relaxed">
                  从管理员上传的技能中选择需要的下载。这里只加载目录，不会自动安装；下载后即可在技能列表中启用和使用。
                </p>
              </div>
              <button
                className={BTN_BORDERED + " ml-auto"}
                onClick={() => setEnterpriseOpen(false)}
              >
                关闭
              </button>
            </div>

            {enterpriseLoading ? (
              <div className="text-ui text-muted mt-5">正在加载企业技能库…</div>
            ) : enterpriseError ? (
              <div className="mt-5">
                <div className="text-ui text-danger whitespace-pre-wrap">{enterpriseError}</div>
                <div className="mt-3 flex items-center gap-2">
                  {onOpenAccount &&
                  (enterpriseCatalog?.code === "login_required" ||
                    enterpriseCatalog?.code === "not_configured") ? (
                    <button
                      className={BTN_ACCENT}
                      onClick={() => {
                        setEnterpriseOpen(false);
                        onOpenAccount();
                      }}
                    >
                      去设置 → 账户登录/配置
                    </button>
                  ) : null}
                  <button
                    className={BTN_BORDERED}
                    onClick={() => void loadEnterpriseCatalog()}
                  >
                    重试
                  </button>
                </div>
              </div>
            ) : (
              <div className="mt-4 divide-y divide-line">
                {(enterpriseCatalog?.catalog ?? []).map((item) => (
                  <div key={item.name} className="py-3 flex items-start gap-3">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-ui font-medium text-ink">
                          {item.display_name || item.name}
                        </span>
                        {item.display_name && item.display_name !== item.name ? (
                          <span className="text-label text-faint">{item.name}</span>
                        ) : null}
                        <span className={BADGE}>v{item.version}</span>
                        {item.mandatory ? <span className={BADGE}>强制</span> : null}
                        {item.installed ? <span className={BADGE}>已安装</span> : null}
                        {item.update_available ? <span className={BADGE}>有新版本</span> : null}
                      </div>
                      <div className="text-meta text-muted mt-1 leading-relaxed">
                        {item.description || "无描述"}
                      </div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      {item.installed ? (
                        <>
                          {item.update_available ? (
                            <button
                              className={BTN_ACCENT}
                              disabled={enterpriseBusy === item.name}
                              onClick={() => void installEnterprise(item)}
                            >
                              {enterpriseBusy === item.name ? "更新中…" : "更新"}
                            </button>
                          ) : null}
                          <button
                            className={BTN_BORDERED}
                            disabled={enterpriseBusy === item.name}
                            onBlur={() => setEnterpriseArmed(null)}
                            onClick={() => {
                              if (enterpriseArmed === item.name) {
                                setEnterpriseArmed(null);
                                void removeEnterprise(item);
                              } else {
                                setEnterpriseArmed(item.name);
                              }
                            }}
                          >
                            {enterpriseArmed === item.name ? "确认移除" : "移除"}
                          </button>
                        </>
                      ) : (
                        <button
                          className={BTN_ACCENT}
                          disabled={enterpriseBusy === item.name}
                          onClick={() => void installEnterprise(item)}
                        >
                          {enterpriseBusy === item.name ? "下载中…" : "下载并使用"}
                        </button>
                      )}
                    </div>
                  </div>
                ))}
                {(enterpriseCatalog?.catalog ?? []).length === 0 ? (
                  <div className="py-6 text-ui text-muted">
                    企业技能库暂时没有可用技能。
                  </div>
                ) : null}
              </div>
            )}
          </div>
        </div>
      ) : null}

      {error ? (
        <div className="text-ui text-red-500 mb-3" role="alert">
          {error}
        </div>
      ) : null}
      {notice ? (
        <div
          role="status"
          className={
            "mb-3 flex items-start gap-2 rounded-lg border px-3 py-2 text-ui " +
            (notice.tone === "ok"
              ? "bg-tealSoft/70 text-tealInk border-tealInk/20"
              : "bg-warnSoft/70 text-warnInk border-warnInk/20")
          }
        >
          <span className="min-w-0">
            <b>{notice.name}</b> {notice.text}
          </span>
          <button
            className="ml-auto shrink-0 opacity-60 hover:opacity-100"
            aria-label={t("common.dismiss")}
            onClick={() => setNotice(null)}
          >
            ✕
          </button>
        </div>
      ) : null}

      {upload ? (
        <div className={`${CARD} p-4 mb-4`}>
          <div className="text-ui font-medium mb-1">{t("skills.review_title")}</div>
          <p className="text-ui text-muted mb-3">{t("skills.review_sub")}</p>
          <div className="text-ui mb-1">
            <span className="font-medium">{upload.display_name || upload.name}</span>
            <span className="text-muted"> — {upload.description || t("skills.no_description")}</span>
          </div>
          <pre className="text-meta bg-paper border border-line rounded-lg p-3 whitespace-pre-wrap max-h-64 overflow-y-auto mb-2">
            {upload.instructions}
          </pre>
          {upload.files?.length ? (
            <div className="text-meta text-muted mb-2">
              {t("skills.bundled_files", { files: upload.files.join(", ") })}
            </div>
          ) : null}
          <div className="flex gap-2 mt-3">
            <button className={BTN_ACCENT} onClick={confirmUpload}>
              {t("skills.install_skill")}
            </button>
            <button className={BTN_BORDERED} onClick={() => setUpload(null)}>
              {t("folder_gate.cancel")}
            </button>
          </div>
        </div>
      ) : null}

      {editor ? (
        <div className={`${CARD} p-4 mb-4`}>
          <div className="text-ui font-medium mb-3">
            {editor.mode === "new"
              ? t("skills.editor_new")
              : t("skills.editor_edit", { name: editor.name })}
          </div>
          <label className={FIELD_LABEL} htmlFor="skill-name">
            {t("skills.name_label")}
          </label>
          <input
            id="skill-name"
            className={`${INPUT} mt-1 mb-3`}
            value={editor.name}
            disabled={editor.mode === "edit"}
            placeholder={t("skills.name_placeholder")}
            onChange={(e) => setEditor({ ...editor, name: e.target.value })}
          />
          <label className={FIELD_LABEL} htmlFor="skill-desc">
            {t("skills.desc_label")}
          </label>
          <input
            id="skill-desc"
            className={`${INPUT} mt-1 mb-3`}
            value={editor.description}
            placeholder={t("skills.desc_placeholder")}
            onChange={(e) => setEditor({ ...editor, description: e.target.value })}
          />
          <label className={FIELD_LABEL} htmlFor="skill-instructions">
            {t("skills.instructions_label")}
          </label>
          <textarea
            id="skill-instructions"
            className={`${INPUT} mt-1 mb-3 min-h-[140px] font-mono`}
            value={editor.instructions}
            placeholder={t("skills.instructions_placeholder")}
            onChange={(e) => setEditor({ ...editor, instructions: e.target.value })}
          />
          <div className="flex gap-2 mt-3">
            <button
              className={BTN_ACCENT}
              disabled={!editor.name.trim() || !editor.instructions.trim()}
              onClick={save}
            >
              {t("skills.save_skill")}
            </button>
            <button className={BTN_BORDERED} onClick={() => setEditor(null)}>
              {t("folder_gate.cancel")}
            </button>
          </div>
        </div>
      ) : null}

      {skills.cachedAt ? <CachedNote at={skills.cachedAt} /> : null}
      <div className={`${CARD} divide-y divide-line`}>
        {skills.loading && !skills.data ? (
          <LoadingRow
            what={
              machine
                ? t("settingsx.skills.loading_what_on", { name: machine.name })
                : t("settingsx.skills.loading_what")
            }
          />
        ) : skills.error && !skills.data && machine ? (
          <UnreachableRow machineName={machine.name} />
        ) : rows.length === 0 && !editor ? (
          <div className="p-5 text-ui text-muted">
            <Trans i18nKey="skills.empty" components={{ b: <b /> }} />
          </div>
        ) : null}
        {rows.map((row) => (
          <div key={`${row.scope}:${row.name}`} className="flex items-center gap-3 px-4 py-3">
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2">
                <span className={`text-ui font-medium ${row.enabled ? "" : "text-muted"}`}>
                  {row.display_name || row.name}
                </span>
                {row.managed ? (
                  <span className={BADGE}>企业</span>
                ) : row.source !== "local" ? (
                  <span className={BADGE}>{row.source}</span>
                ) : null}
                {row.shadowed ? (
                  <span className={BADGE}>被企业技能覆盖</span>
                ) : null}
                {row.managed && row.version ? (
                  <span className={BADGE}>v{row.version}</span>
                ) : null}
                {/* §6: a rich skill must not look identical to a one-file one. Styled as a
                    chip with a folder icon so it READS as clickable (live drive: plain
                    text hid the affordance). */}
                {row.files ? (
                  machine ? (
                    <span
                      className="inline-flex items-center gap-1 text-label px-1.5 py-0.5 rounded-md border border-line bg-paper text-muted shrink-0"
                      title={t("settingsx.skills.files_live_on", { name: machine.name })}
                    >
                      <Icon name="folder" size={11} /> {t("skills.file_count", { count: row.files })}
                    </span>
                  ) : (
                    <button
                      className="inline-flex items-center gap-1 text-label px-1.5 py-0.5 rounded-md border border-line bg-paper text-muted hover:text-ink hover:border-lineStrong shrink-0"
                      title={t("skills.show_folder")}
                      onClick={() => revealSkill(row.name)}
                    >
                      <Icon name="folder" size={11} /> {t("skills.file_count", { count: row.files })}
                    </button>
                  )
                ) : null}
              </div>
              {/* Full description, wrapping — a skill's one-liner is its menu entry; cutting
                  it mid-word hid what the skill does (live drive). */}
              <div className="text-meta text-muted leading-relaxed">{row.description}</div>
            </div>
            {!row.managed ? (
              <>
                <button
                  className={BTN_BORDERED}
                  title={t("skills.edit_tip")}
                  onClick={() =>
                    setEditor({
                      mode: "edit",
                      name: row.name,
                      description: row.description,
                      instructions: row.instructions,
                    })
                  }
                >
                  <Icon name="pencil" size={13} />
                </button>
                <button
                  className={BTN_BORDERED}
                  aria-label={t("skills.delete_aria", { name: row.name })}
                  onClick={() => remove(row)}
                  onBlur={() => setArmedDelete(null)}
                >
                  {armedDelete === row.name ? (
                    t("skills.confirm_delete")
                  ) : (
                    <Icon name="trash" size={13} />
                  )}
                </button>
              </>
            ) : null}
            <label
              className="inline-flex items-center gap-1.5 text-meta text-muted"
              title={row.mandatory ? "管理员已设为强制启用" : undefined}
            >
              <input
                type="checkbox"
                role="switch"
                aria-label={t("skills.enabled_aria", { name: row.name })}
                checked={row.enabled}
                disabled={row.mandatory}
                onChange={(e) => {
                  const on = e.target.checked;
                  updateSkill(row.name, { enabled: on }, mid).then((res) => {
                    if (!fail(res))
                      setNotice({
                        name: row.name,
                        text: on ? CONFIRMATION : OFF_NOTE,
                        tone: on ? "ok" : "warn",
                      });
                    refresh();
                  });
                }}
              />
              {t("skills.on")}
            </label>
          </div>
        ))}
      </div>

    </section>
  );
}
