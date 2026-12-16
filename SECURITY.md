# Sicurezza di Cassaforte

## Come funziona
- **Cifratura**: AES-256-GCM (autenticata: qualsiasi modifica al file viene rilevata).
- **Chiave**: derivata dalla master password con scrypt (N=2^16, r=8, p=1, salt casuale da 16 byte). La master password non viene mai salvata.
- **Dati**: tutto resta in `%APPDATA%\Cassaforte`. Nessun account, nessuna rete: l'app non fa connessioni.
- **Appunti**: le password copiate non entrano nella cronologia di Windows e vengono svuotate dopo 30 s, al blocco e all'uscita.
- **Blocco**: per inattività e quando la finestra viene ridotta a icona; alla chiusura la chiave in memoria viene scartata.

## Revisione di sicurezza (v1.1.1)
Corretti in questa versione:

| Gravità | Problema | Correzione |
|---|---|---|
| Alta | "Apri sito" apriva qualsiasi indirizzo (`file:///…exe`, `ms-msdt:`…), anche da un CSV importato | Si aprono solo URL `http`/`https` validi |
| Media | Dopo "Cambia master password" restava il `.bak` cifrato con la vecchia password | La copia viene eliminata dopo il cambio |
| Media | Parametri scrypt letti dal file senza limiti (file manipolato = blocco del PC per memoria) | Limiti sui parametri, file rifiutato come danneggiato |
| Media | Nome, note e categoria interpretati come HTML dalle etichette Qt | Tutto il testo dell'utente è mostrato come testo semplice |
| Bassa | Appunti non svuotati all'uscita; widget con la password restavano in memoria dopo il blocco; i pallini rivelavano la lunghezza | Appunti svuotati, widget eliminati, 12 pallini fissi |

## Limiti noti (cosa Cassaforte non può fare)
- Non protegge da un computer già compromesso (keylogger, malware che legge la memoria o lo schermo).
- Python non permette di azzerare con certezza le stringhe in memoria: la master password e le password aperte possono restare in RAM fino al riuso della memoria.
- Un file CSV esportato **non è cifrato**. Anche i backup manuali restano cifrati con la master password di quel momento.
- Il blocco non scatta con Win+L o con lo screensaver, solo per inattività/riduzione a icona.
- L'eseguibile non è firmato digitalmente: SmartScreen può mostrare un avviso al primo avvio. Controlla l'impronta SHA-256 dell'installer riportata nella pagina della release.

## Segnalare un problema
Apri una segnalazione privata su GitHub (Security > Report a vulnerability) oppure una issue per bug non sensibili.
