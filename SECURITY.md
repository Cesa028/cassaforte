# Sicurezza di Cassaforte

## Come funziona
- **Cifratura**: AES-256-GCM (autenticata: qualsiasi modifica al file viene rilevata).
- **Chiavi** (formato 2): una chiave dati casuale da 256 bit cifra l'archivio (AES-256-GCM). Questa chiave è a sua volta cifrata due volte: con la master password e con la chiave di recupero (scrypt N=2^16, r=8, p=1, salt casuale da 16 byte ciascuna). Né la master password né la chiave dati sono mai scritte su disco. Cambiando la master la chiave dati viene rigenerata, quindi una vecchia copia del file non apre i dati attuali.
- **Recupero**: la chiave di recupero (150 bit casuali) si vede una volta alla creazione e poi solo reinserendo la master. Non si usa l'email: l'app non ha server e non si connette alla rete, quindi un reset via email non si può fare senza aggiungere un servizio esterno che dovrebbe conoscere i tuoi dati di accesso.
- **Dati**: tutto resta in `%APPDATA%\Cassaforte`. Nessun account e nessuna connessione automatica: l'app va in rete soltanto per cercare aggiornamenti: quando premi «Cerca aggiornamenti» e, finché non lo disattivi in Impostazioni, una volta all'avvio, e per scaricare le icone dei siti salvati (disattivabile).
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


## Aggiornamenti automatici (v1.3.0)

- Il controllo parte dal pulsante in Informazioni e, se non lo disattivi in Impostazioni, in silenzio all'avvio (3 secondi dopo l'apertura): in quel caso compare solo una notifica «È disponibile Cassaforte X», senza scaricare nulla. La richiesta va a `api.github.com` con un User-Agent fisso: non contiene versione, utente, archivio né altri dati.
- Si accetta solo una release più recente (mai un downgrade), non bozza né pre-release, con un file chiamato esattamente `Cassaforte-Setup-X.Y.Z.exe` all'indirizzo atteso di `github.com/Cesa028/cassaforte`. I reindirizzamenti sono seguiti solo verso HTTPS su host di GitHub.
- Prima dell'installazione si controllano dimensione e SHA-256 pubblicati da GitHub; un file diverso o incompleto viene scartato.
- **Limite noto:** l'installer non è firmato digitalmente. La fiducia poggia su HTTPS e sull'account GitHub `Cesa028`: chi ne prendesse il controllo potrebbe pubblicare un aggiornamento malevolo. Proteggi l'account con l'autenticazione a due fattori.

## Icone dei siti (v1.4.0)

- Le icone si scaricano **dal sito stesso** (`https://sito/favicon.ico` o l'icona dichiarata nella pagina), mai da servizi terzi: nessun altro viene a sapere quali siti hai salvato. Il sito che le serve vede una normale visita da parte tua.
- Solo HTTPS, solo verso indirizzi pubblici: `localhost`, reti private e link-local sono rifiutati, anche dopo un reindirizzamento (un CSV importato potrebbe contenere indirizzi interni). Limiti di dimensione e di tempo.
- L'immagine viene sempre ridecodificata e ridotta a PNG 64 px da Qt: il file originale non viene mai salvato né eseguito.
- Le icone stanno **dentro l'archivio cifrato**, non in file separati: su disco non compaiono né i nomi dei siti né le immagini. Si disattivano in Impostazioni.

## Sblocco con Windows Hello (v1.5.0)

- Si attiva da Impostazioni. Windows crea una chiave RSA legata al computer (nel TPM) che si usa solo dopo la verifica di Windows Hello (impronta, volto o PIN). La chiave privata non esce mai dal TPM.
- La firma RSA PKCS#1 di un valore fisso è sempre uguale: da quella si ricava (HKDF-SHA256) un segreto di 32 byte che avvolge la chiave dati dell'archivio (AES-256-GCM, terzo avvolgimento oltre a master e chiave di recupero). Su disco restano solo il nome pubblico della credenziale, il sale e la chiave dati cifrata. Il segreto sta dentro il contenuto cifrato, per poterlo riavvolgere quando cambi master o chiave di recupero senza ripetere la verifica.
- Chi ha il tuo PC sbloccato **e** supera la verifica di Windows Hello apre l'archivio: scegli un PIN robusto. Togliere l'opzione cancella la chiave da Windows e ruota la chiave dati: le vecchie copie non si aprono più con quella credenziale.
- L'archivio resta legato a questo computer: su un altro PC (o dopo un reset del TPM) la credenziale non esiste e si usa la master password o la chiave di recupero.

## Carte (v1.6.0)

- I dati delle carte stanno nel contenuto cifrato dell'archivio, come le password: su disco non compaiono né numeri né PIN.
- Numero, CVC, PIN e Key6 sono nascosti finché non si preme l'occhio; la copia negli appunti si cancella da sola come per le password. Il numero non è ricercabile.
- L'esportazione CSV **non include mai le carte**.
- Cassaforte per Android 1.0.0 conserva i dati delle carte quando salva l'archivio, ma le mostra come voci senza dettagli: la gestione delle carte arriverà anche lì.

## Aspetto (v1.7.0)

- Solo grafica: nuovo stile in tema chiaro e scuro, senza modifiche a cifratura, formato dell'archivio o rete.
