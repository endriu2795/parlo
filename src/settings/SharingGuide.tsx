import { useState } from "react";
import { ExternalLink } from "lucide-react";
import { api } from "../api";
import { t } from "../i18n";
import { Advanced, Hint } from "./controls";

const flowSchema = JSON.stringify({
  type: "object",
  properties: {
    fileName: { type: "string", pattern: "^PARLO - [^/\\\\]+ - [0-9a-f-]{36}\\.md$" },
    content: { type: "string" },
    message: { type: "string", maxLength: 300 },
  },
  required: ["fileName", "content", "message"],
}, null, 2);

function TeamsFileSteps() {
  const [copy, setCopy] = useState<"ready" | "copied" | "manual">("ready");
  return <ol>
    <li>{t("Crea un flusso cloud istantaneo con «Alla ricezione di una richiesta HTTP». Seleziona «Chiunque» solo se consentito dalla tua organizzazione. Chi conosce l’URL può avviare il flusso.")}</li>
    <li>{t("Incolla lo schema nel campo «Schema JSON del corpo della richiesta» del trigger.")}
      <div>
        <button type="button" className="text-button" onClick={async () => {
          try {
            await navigator.clipboard.writeText(flowSchema);
            setCopy("copied");
          } catch {
            setCopy("manual");
          }
        }}>{copy === "copied" ? t("Schema copiato") : t("Copia schema JSON")}</button>
      </div>
      {copy === "manual" && <textarea aria-label={t("Schema JSON")} readOnly rows={6} value={flowSchema} onFocus={event => event.target.select()} />}
    </li>
    <li>{t("SharePoint → Crea file. Seleziona il sito e la cartella del canale. Dai contenuti dinamici scegli fileName per il nome e content per il contenuto.")}</li>
    <li>{t("SharePoint → Ottieni proprietà file. Seleziona lo stesso sito e la raccolta documenti. Come ID usa ItemId di «Crea file».")}</li>
    <li>{t("Teams → Pubblica un messaggio in una chat o un canale. Scegli il canale e inserisci nel messaggio i campi dinamici message e Collegamento all’elemento.")}</li>
    <li>{t("Come ultima azione aggiungi «Risposta» con codice 200 e corpo PARLO_OK. Lascia disattivata la risposta asincrona.")}</li>
    <li>{t("Salva il flusso e copia l’URL HTTP POST del trigger qui sotto. Premi «Salva URL del flusso», poi «Salva modifiche».")}</li>
  </ol>;
}

export default function SharingGuide({ kind, file }: { kind: "slack" | "teams"; file: boolean }) {
  const [error, setError] = useState("");
  const slack = kind === "slack";
  const hint = slack
    ? file ? t("Il bot invia la trascrizione completa come allegato. Serve il permesso files:write.")
      : t("Fino a 39.000 caratteri. Per le call lunghe scegli File Markdown.")
    : file ? t("Serve Power Automate Premium. Un flusso dedicato salva il file in SharePoint e pubblica il link su Teams.")
      : t("Fino a 27 KB per messaggio, inclusa la formattazione. Per le call lunghe scegli File Markdown.");
  return <div className="sharing-guide">
    <Hint>{hint}</Hint>
    <Advanced label={slack ? t("Come configurare Slack") : t("Come configurare Teams")}>
      {(slack || file) && <div>
        <button type="button" className="text-button" onClick={() => {
          setError("");
          void api.openEndpointGuide(slack ? "slack_apps" : "power_automate").catch(e => setError(String(e)));
        }}>{slack ? t("Apri Slack Apps") : t("Apri Power Automate")} <ExternalLink size={13} /></button>
        {error && <Hint tone="error">{error}</Hint>}
      </div>}
      {slack && file && <ol>
        <li>{t("Apri la tua app Slack o creane una nel workspace del canale.")}</li>
        <li>{t("In OAuth & Permissions → Scopes → Bot Token Scopes aggiungi files:write. Lascia vuoti gli User Token Scopes se crei una nuova app.")}</li>
        <li>{t("Premi Install to Workspace o Reinstall to Workspace e autorizza l’app. Copia il Bot User OAuth Token che inizia con xoxb-.")}</li>
        <li>{t("Invita il bot nel canale Slack. Apri i dettagli del canale e copia l’ID in fondo alla finestra.")}</li>
        <li>{t("Inserisci ID e token qui sotto. Premi «Salva token», poi «Salva modifiche».")}</li>
      </ol>}
      {slack && !file && <ol>
        <li>{t("Apri la tua app Slack e attiva Incoming Webhooks.")}</li>
        <li>{t("Premi Add New Webhook to Workspace, scegli il canale e autorizza l’app.")}</li>
        <li>{t("Incolla l’URL qui sotto. Premi «Salva webhook», poi «Salva modifiche».")}</li>
      </ol>}
      {!slack && file && <TeamsFileSteps />}
      {!slack && !file && <ol>
        <li>{t("In Teams apri il menu del canale → Workflows. Scegli il modello che pubblica nel canale quando riceve una richiesta webhook.")}</li>
        <li>{t("Seleziona il canale e crea il flusso. PARLO richiede un webhook utilizzabile tramite il solo URL. Tieni privato l’indirizzo.")}</li>
        <li>{t("Incolla l’URL qui sotto. Premi «Salva webhook», poi «Salva modifiche».")}</li>
      </ol>}
    </Advanced>
  </div>;
}
