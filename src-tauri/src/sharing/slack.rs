use super::{filename_part, main_window, webhook_fingerprint, SharedTranscript, Sharing};
use crate::{locale::tr, Result};
use jiff::{tz::TimeZone, Timestamp};
use reqwest::blocking::{Client, RequestBuilder};
use serde_json::{json, Value};
use std::{io::Read, time::Duration};

fn credential() -> Result<keyring::Entry> {
    keyring::Entry::new("Parlo.Sharing", "slack-bot").map_err(|_| {
        tr(
            "Portachiavi non disponibile.",
            "Credential store unavailable.",
        )
        .into()
    })
}

fn saved_token() -> Result<Option<String>> {
    match credential()?.get_password() {
        Ok(token) => Ok(Some(token)),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(_) => Err(tr(
            "Impossibile leggere il token Slack.",
            "Could not read the Slack token.",
        )
        .into()),
    }
}

fn require_token() -> Result<String> {
    saved_token()?.ok_or_else(|| {
        tr(
            "Salva il token del bot in Impostazioni → Condivisione → Slack.",
            "Save the bot token in Settings → Sharing → Slack.",
        )
        .into()
    })
}

#[tauri::command]
pub fn slack_bot_token(window: tauri::WebviewWindow, value: Option<String>) -> Result<bool> {
    main_window(&window)?;
    let Some(value) = value else {
        return Ok(saved_token()?.is_some());
    };
    let token = value.trim();
    if value.is_empty() {
        return match credential()?.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => Ok(false),
            Err(_) => Err(tr(
                "Impossibile rimuovere il token Slack.",
                "Could not remove the Slack token.",
            )
            .into()),
        };
    }
    if !token.starts_with("xoxb-")
        || token.len() <= 5
        || token.len() > 2048
        || !token.bytes().all(|b| b.is_ascii_graphic())
    {
        return Err(tr(
            "Inserisci il Bot User OAuth Token di Slack che inizia con xoxb-.",
            "Enter the Slack Bot User OAuth Token starting with xoxb-.",
        )
        .into());
    }
    credential()?.set_password(token).map_err(|_| {
        tr(
            "Impossibile salvare il token Slack nel portachiavi.",
            "Could not save the Slack token to the credential store.",
        )
    })?;
    Ok(true)
}

fn validate_channel(channel: &str) -> Result<()> {
    if !(channel.starts_with('C') || channel.starts_with('G'))
        || !(2..=32).contains(&channel.len())
        || !channel
            .bytes()
            .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit())
    {
        return Err(tr(
            "Inserisci l’ID del canale Slack (es. C0123456789).",
            "Enter the Slack channel ID (e.g. C0123456789).",
        )
        .into());
    }
    Ok(())
}

pub fn check_settings(sharing: &mut Sharing) -> Result<()> {
    if sharing.slack && sharing.slack_file {
        validate_channel(&sharing.slack_channel)?;
        require_token()?;
    } else if validate_channel(&sharing.slack_channel).is_err() {
        // A discarded draft in the hidden field must not block webhook settings.
        sharing.slack_channel.clear();
    }
    Ok(())
}

pub(super) fn fingerprint(channel: &str) -> String {
    webhook_fingerprint(&format!("slack-file:{channel}"))
}

fn api_response(bytes: &[u8]) -> Result<Value> {
    let reply: Value = serde_json::from_slice(bytes)
        .map_err(|_| tr("Risposta Slack non valida.", "Invalid Slack response."))?;
    if reply["ok"] == true {
        return Ok(reply);
    }
    let message = match reply["error"].as_str() {
        Some("missing_scope") => tr(
            "Aggiungi files:write in Bot Token Scopes e reinstalla l’app Slack nel workspace.",
            "Add files:write to Bot Token Scopes and reinstall the Slack app in the workspace.",
        ),
        Some(
            "invalid_auth" | "not_authed" | "token_revoked" | "token_expired" | "account_inactive",
        ) => tr(
            "Token Slack non valido o scaduto. Aggiorna il Bot User OAuth Token.",
            "Invalid or expired Slack token. Update the Bot User OAuth Token.",
        ),
        Some("channel_not_found" | "not_in_channel" | "no_permission" | "invalid_channel") => tr(
            "Verifica l’ID del canale Slack e invita il bot nel canale.",
            "Check the Slack channel ID and invite the bot to the channel.",
        ),
        Some("file_type_not_allowed" | "file_uploads_disabled") => tr(
            "Il workspace Slack blocca il caricamento di questo file.",
            "The Slack workspace blocks this file upload.",
        ),
        _ => {
            return Err(match reply["error"].as_str() {
                Some(code)
                    if code.len() <= 64
                        && code.bytes().all(|b| b.is_ascii_lowercase() || b == b'_') =>
                {
                    format!("Slack: {code}")
                }
                _ => tr(
                    "Slack non ha confermato l’invio.",
                    "Slack did not confirm delivery.",
                )
                .into(),
            })
        }
    };
    Err(message.into())
}

fn send(request: RequestBuilder) -> Result<Vec<u8>> {
    let response = request.send().map_err(|_| {
        tr(
            "Slack non ha risposto. Verifica il canale prima di riprovare.",
            "No response from Slack. Check the channel before trying again.",
        )
    })?;
    if response.status() != reqwest::StatusCode::OK {
        return Err(format!("Slack: HTTP {}", response.status().as_u16()));
    }
    let mut bytes = Vec::new();
    response
        .take(1024 * 1024)
        .read_to_end(&mut bytes)
        .map_err(|_| tr("Risposta Slack incompleta.", "Incomplete Slack response."))?;
    Ok(bytes)
}

fn upload(
    client: &Client,
    token: &str,
    channel: &str,
    info: &SharedTranscript,
    text: &str,
    mut post: impl FnMut(RequestBuilder) -> Result<Vec<u8>>,
) -> Result<()> {
    validate_channel(channel)?;
    let title = filename_part(&info.title, 120, "PARLO");
    let date = info
        .created_at
        .parse::<Timestamp>()
        .map_err(|_| {
            tr(
                "Data della trascrizione non valida.",
                "Invalid transcript date.",
            )
        })?
        .to_zoned(TimeZone::system());
    let publisher = filename_part(&info.publisher, 80, "PARLO");
    let minutes = (info.duration_ms.unwrap_or_default().max(0) + 59_999) / 60_000;
    let comment = format!(
        "{title}\n{} · {minutes} min · {publisher}",
        date.strftime("%Y-%m-%d %H:%M")
    );
    let form = form_urlencoded::Serializer::new(String::new())
        .append_pair("filename", &format!("{title}.md"))
        .append_pair("length", &text.len().to_string())
        .finish();
    let ticket = api_response(&post(
        client
            .post("https://slack.com/api/files.getUploadURLExternal")
            .bearer_auth(token)
            .header("Content-Type", "application/x-www-form-urlencoded")
            .body(form),
    )?)?;
    let invalid_ticket = tr(
        "Destinazione di caricamento Slack non valida.",
        "Invalid Slack upload destination.",
    );
    let id = ticket["file_id"]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or(invalid_ticket)?;
    let url = ticket["upload_url"]
        .as_str()
        .and_then(|s| reqwest::Url::parse(s).ok())
        .filter(|url| {
            url.scheme() == "https"
                && url.host_str() == Some("files.slack.com")
                && url.port().is_none()
                && url.username().is_empty()
                && url.password().is_none()
        })
        .ok_or(invalid_ticket)?;

    // The signed upload URL takes raw bytes. Only Slack's Web API gets the bot token.
    post(
        client
            .post(url)
            .header("Content-Type", "application/octet-stream")
            .body(text.to_owned()),
    )?;
    let payload = json!({
        "files": [{"id": id, "title": title}],
        "channel_id": channel,
        "initial_comment": comment,
    });
    api_response(&post(
        client
            .post("https://slack.com/api/files.completeUploadExternal")
            .bearer_auth(token)
            .header("Content-Type", "application/json")
            .body(payload.to_string()),
    )?)?;
    Ok(())
}

pub(super) fn publish(channel: &str, info: &SharedTranscript, text: &str) -> Result<String> {
    let client = Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(Duration::from_secs(45))
        .build()
        .map_err(|_| tr("Client HTTP non disponibile.", "HTTP client unavailable."))?;
    upload(&client, &require_token()?, channel, info, text, send)?;
    Ok(fingerprint(channel))
}

#[cfg(test)]
mod tests {
    use super::*;
    use reqwest::header::AUTHORIZATION;

    fn call() -> SharedTranscript {
        SharedTranscript {
            id: "synthetic".into(),
            publisher_id: "synthetic".into(),
            publisher: "Giulia".into(),
            title: "Riunione qualità".into(),
            created_at: "2026-01-20T10:00:00Z".into(),
            published_at: "2026-01-20T11:00:00Z".into(),
            duration_ms: Some(3_600_000),
        }
    }

    #[test]
    fn long_transcript_is_uploaded_intact_and_shared_only_after_completion() {
        let client = Client::builder().no_proxy().build().unwrap();
        let text = "**[00:00] Giulia**\n\nQualità, caffè ☕\n\n".repeat(2000);
        let mut steps = 0;
        upload(&client, "synthetic", "C012345", &call(), &text, |builder| {
            let request = builder.build().unwrap();
            let body = request.body().unwrap().as_bytes().unwrap();
            let auth = request.headers().get(AUTHORIZATION);
            steps += 1;
            match steps {
                1 => {
                    assert_eq!(request.url().as_str(), "https://slack.com/api/files.getUploadURLExternal");
                    assert_eq!(auth.unwrap(), "Bearer synthetic");
                    let form: std::collections::HashMap<_, _> = form_urlencoded::parse(body).collect();
                    assert_eq!(form["filename"], "Riunione qualità.md");
                    assert_eq!(form["length"], text.len().to_string());
                    Ok(br#"{"ok":true,"file_id":"F1","upload_url":"https://files.slack.com/upload/v1/test"}"#.to_vec())
                }
                2 => {
                    assert_eq!(request.url().as_str(), "https://files.slack.com/upload/v1/test");
                    assert!(auth.is_none());
                    assert_eq!(body, text.as_bytes());
                    Ok(b"OK".to_vec())
                }
                3 => {
                    assert_eq!(request.url().as_str(), "https://slack.com/api/files.completeUploadExternal");
                    assert_eq!(auth.unwrap(), "Bearer synthetic");
                    let payload: Value = serde_json::from_slice(body).unwrap();
                    assert_eq!(payload["channel_id"], "C012345");
                    assert_eq!(payload["files"][0]["id"], "F1");
                    assert!(payload["initial_comment"].as_str().unwrap().contains("60 min · Giulia"));
                    Ok(br#"{"ok":true,"files":[{"id":"F1"}]}"#.to_vec())
                }
                _ => panic!("unexpected Slack request"),
            }
        }).unwrap();
        assert_eq!(steps, 3);
    }

    #[test]
    fn rejects_invalid_ticket_or_unsuccessful_completion() {
        let client = Client::builder().no_proxy().build().unwrap();
        let mut steps = 0;
        let result = upload(&client, "synthetic", "C123", &call(), "short", |_| {
            steps += 1;
            Ok(br#"{"ok":true,"file_id":"F1","upload_url":"https://files.slack.com.example.org/test"}"#.to_vec())
        });
        assert!(result.is_err());
        assert_eq!(steps, 1);
        let mut replies = [
            br#"{"ok":true,"file_id":"F1","upload_url":"https://files.slack.com/upload/v1/test"}"#
                .to_vec(),
            b"OK".to_vec(),
            br#"{"ok":false,"error":"not_in_channel"}"#.to_vec(),
        ]
        .into_iter();
        let result = upload(&client, "synthetic", "C123", &call(), "short", |_| {
            Ok(replies.next().unwrap())
        });
        assert!(result.unwrap_err().contains("bot"));
        assert!(replies.next().is_none());
        assert!(api_response(br#"{"ok":false,"error":"missing_scope"}"#)
            .unwrap_err()
            .contains("files:write"));
    }

    #[test]
    fn existing_settings_keep_webhooks_and_file_destinations_are_distinct() {
        let mut settings: Sharing =
            serde_json::from_str(r#"{"slack":true,"auto_slack":true}"#).unwrap();
        assert!(settings.automatic("slack"));
        assert!(!settings.slack_file);
        settings.slack_channel = "#discarded".into();
        assert!(check_settings(&mut settings).is_ok());
        assert!(settings.slack_channel.is_empty());
        settings.slack_file = true;
        assert!(check_settings(&mut settings).is_err());
        assert!(validate_channel("#general").is_err());
        assert!(validate_channel("G123456").is_ok());
        assert_ne!(fingerprint("C123"), fingerprint("C456"));
        assert_ne!(
            fingerprint("C123"),
            webhook_fingerprint("https://example.com/abc")
        );
    }
}
