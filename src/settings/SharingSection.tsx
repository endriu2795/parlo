import { useEffect, useState } from "react";
import { Folder } from "lucide-react";
import { api } from "../api";
import { t } from "../i18n";
import type { Settings } from "../types";
import { Actions, Field, Group, Hint, Switch, type SectionProps } from "./controls";
import SharingGuide from "./SharingGuide";

export default function SharingSection({ draft, update, busy, setError }: SectionProps) {
  const sharing: NonNullable<Settings["sharing"]> = draft.sharing ?? { name: "", folder: "", slack: false, teams: false };
  const [botToken, setBotToken] = useState("");
  const [tokenSaved, setTokenSaved] = useState(false);
  const showFileSettings = sharing.slack && sharing.slack_file;
  useEffect(() => {
    if (!showFileSettings) return;
    let active = true;
    void api.slackBotToken().then(saved => {
      if (active) setTokenSaved(saved);
    }).catch(error => {
      if (active) setError(String(error));
    });
    return () => { active = false; };
  }, [showFileSettings]);
  const [message, setMessage] = useState("");
  const [working, setWorking] = useState(false);
  const run = async (task: () => Promise<void>) => {
    setError("");
    setMessage("");
    setWorking(true);
    try { await task(); }
    catch (error) { setError(String(error)); }
    finally { setWorking(false); }
  };
  return <>
    <Group title={t("Chi pubblica")} description={t("Condividi solo la trascrizione testuale. Audio, video, allegati e chat restano fuori.")}>
      <Field label={t("Nome da mostrare")}>
        <input maxLength={80} value={sharing.name} placeholder={t("Facoltativo")} onChange={event => update({ sharing: { ...sharing, name: event.target.value } })} />
      </Field>
    </Group>
    <Group title={t("Cartella condivisa")} description={t("Usa una cartella di Google Drive o OneDrive a cui hanno accesso anche i colleghi.")}>
      <div className="sharing-folder">
        <Folder size={18} aria-hidden="true" />
        <div>
          <strong>{sharing.folder ? t("Cartella selezionata") : t("Nessuna cartella selezionata")}</strong>
          <p className="sharing-folder-path">{sharing.folder || t("Scegli la cartella sincronizzata sul computer.")}</p>
        </div>
      </div>
      <Actions>
        <button className="secondary-button" disabled={busy || working} onClick={() => void run(async () => {
          const folder = await api.sharingPickFolder();
          if (folder && folder !== sharing.folder) update({ sharing: { ...sharing, folder, auto_folder: false, read_shared: false, expire_with_archive: false } });
        })}>{sharing.folder ? t("Cambia cartella") : t("Scegli cartella")}</button>
        {sharing.folder && <button className="text-button" disabled={busy || working}
          onClick={() => update({ sharing: { ...sharing, folder: "", auto_folder: false, read_shared: false, expire_with_archive: false } })}>{t("Scollega cartella")}</button>}
      </Actions>
      <Hint>{t("PARLO salva una copia del testo in formato Markdown (.md). Drive o OneDrive la rende disponibile agli altri quando la sincronizzazione è attiva.")}</Hint>
      {sharing.folder && <>
        <Switch label={t("Mostra le trascrizioni dei colleghi")} hint={t("Le trascrizioni trovate in questa cartella compaiono nella barra laterale di PARLO.")} checked={!!sharing.read_shared}
          onChange={read_shared => update({ sharing: { ...sharing, read_shared } })} />
        <Switch label={t("Condividi automaticamente le nuove trascrizioni")} hint={t("Salva una copia in questa cartella appena una trascrizione è completata. Se disattivato, puoi pubblicarla dal menu della call.")}
          checked={!!sharing.auto_folder} onChange={auto_folder => update({ sharing: { ...sharing, auto_folder } })} />
        <div className="sharing-retention">
          <Switch label={t("Elimina le copie quando scadono nell’archivio")}
            hint={t("Usa la durata impostata in Archivio. Vale anche per le copie già pubblicate da questo PARLO: dopo la sincronizzazione, vengono rimosse anche per i colleghi.")}
            checked={!!sharing.expire_with_archive} disabled={busy}
            onChange={expire_with_archive => update({ sharing: { ...sharing, expire_with_archive } })} />
        </div>
      </>}
    </Group>
    <Group title={t("Canali")}>
      {([
        ["slack", "auto_slack", "Slack", "slack_file"],
        ["teams", "auto_teams", "Teams", "teams_file"],
      ] as const).map(([kind, automatic, label, format]) => <div className="sharing-channel" key={kind}>
        <Switch label={<>{label} <span className="sharing-channel-state" aria-hidden="true">
          {sharing[kind] ? t("Attivo") : t("Disattivato")}
        </span></>} checked={sharing[kind]}
          onChange={enabled => update({ sharing: { ...sharing, [kind]: enabled, [automatic]: enabled && !!sharing[automatic] } })} />
        {sharing[kind] && <>
          <Switch label={t("Pubblica automaticamente")} hint={t("Invia ogni nuova trascrizione completata a questa destinazione.")}
            checked={!!sharing[automatic]}
            onChange={value => update({ sharing: { ...sharing, [automatic]: value } })} />
          <Field label={t("Formato di invio")}>
            <select value={sharing[format] ? "file" : "webhook"} disabled={busy || working}
              onChange={event => {
                setMessage("");
                update({ sharing: { ...sharing, [format]: event.target.value === "file" } });
              }}>
              <option value="file">{t("File Markdown (.md)")}</option>
              <option value="webhook">{t("Messaggio via webhook")}</option>
            </select>
          </Field>
          <SharingGuide key={String(!!sharing[format])} kind={kind} file={!!sharing[format]} />
          {kind === "slack" && showFileSettings ? <>
            <Field label={t("ID canale Slack")} hint={t("Copia l’ID dai dettagli del canale e invita il bot nel canale.")}>
              <input value={sharing.slack_channel ?? ""} placeholder="C0123456789" autoComplete="off" spellCheck={false}
                onChange={event => update({ sharing: { ...sharing, slack_channel: event.target.value.trim() } })} />
            </Field>
            <Field label="Bot User OAuth Token" hint={t("In Slack aggiungi files:write in Bot Token Scopes e reinstalla l’app nel workspace.")}>
              <input type="password" autoComplete="off" value={botToken} disabled={busy || working}
                onChange={event => setBotToken(event.target.value)} placeholder={tokenSaved ? t("Token salvato") : "xoxb-…"} />
            </Field>
            <Actions>
              <button className="secondary-button" disabled={busy || working || !botToken.trim()} onClick={() => void run(async () => {
                setTokenSaved(await api.slackBotToken(botToken.trim()));
                setBotToken("");
                setMessage(t("Token salvato nel portachiavi. Salva le modifiche per applicare le impostazioni del canale."));
              })}>{t("Salva token")}</button>
              {tokenSaved && <button className="text-button" disabled={busy || working} onClick={() => void run(async () => {
                setTokenSaved(await api.slackBotToken(""));
                setBotToken("");
                setMessage(t("Token rimosso. Per sospendere gli invii disattiva Slack e salva le modifiche."));
              })}>{t("Rimuovi token")}</button>}
            </Actions>
          </> : <WebhookField key={format + String(!!sharing[format])}
            destination={kind === "teams" && sharing.teams_file ? "teams-file" : kind}
            label={label} disabled={busy || working} run={run} />}
        </>}
      </div>)}
      {message && <Hint>{message}</Hint>}
    </Group>
  </>;
}

function WebhookField({ destination, label, disabled, run }: {
  destination: "teams" | "teams-file" | "slack";
  label: string;
  disabled: boolean;
  run: (task: () => Promise<void>) => Promise<void>;
}) {
  const [url, setUrl] = useState("");
  const [saved, setSaved] = useState(false);
  const flow = destination === "teams-file";
  useEffect(() => {
    let active = true;
    void api.sharingWebhook(destination).then(value => {
      if (active) setSaved(value);
    }).catch(() => { /* The save action reports credential store errors. */ });
    return () => { active = false; };
  }, [destination]);
  return <>
    <Field label={flow ? t("URL HTTP POST del flusso") : t("URL webhook {0}", label)}>
      <input type="password" autoComplete="off" value={url} disabled={disabled}
        onChange={event => setUrl(event.target.value)} placeholder={saved ? t("URL salvato") : "https://"} />
    </Field>
    <Actions>
      <button className="secondary-button" disabled={disabled || !url.trim()} onClick={() => void run(async () => {
        await api.sharingWebhook(destination, url);
        setUrl("");
        setSaved(true);
      })}>{flow ? t("Salva URL del flusso") : t("Salva webhook")}</button>
    </Actions>
    {saved && !url && <Hint>{flow ? t("URL del flusso salvato nel portachiavi.") : t("Webhook {0} salvato nel portachiavi.", label)}</Hint>}
  </>;
}
