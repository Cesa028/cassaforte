# Trasferimento tra dispositivi

Lo stesso protocollo in `transfer.py` (Windows) e `net/Transfer.kt` (Android). I test dei due progetti usano gli stessi valori di prova e si collegano tra loro.

## Ricerca in rete
mDNS, servizio `_cassaforte._tcp`, solo mentre la schermata è aperta. Nome dell'istanza: `Cassaforte-<id casuale>`. TXT: `id`, `v` (versione), `n` (nome del dispositivo), `s` (1 se ha un archivio da inviare). In alternativa si scrive l'indirizzo a mano. Si accettano solo indirizzi IPv4 privati.

## Collegamento
TCP, porta 47820 (o una delle nove successive se è occupata). Ogni cornice è formata da 4 byte di lunghezza (big endian) e contenuto.

1. `f1`, da chi inizia: JSON `{app, v, name, action, commit}`. `action` è `send` o `receive`, dal punto di vista di chi inizia. `commit` = SHA-256 di chiave e nonce, che si rivelano solo dopo.
2. `f2`, da chi risponde: `{v, name, key, nonce}`, oppure `{error}` con `busy`, `empty` o `version`.
3. `f3`, da chi inizia: `{key, nonce}`. Chi risponde controlla che corrispondano a `commit`.

Le chiavi sono ECDH P-384 usa e getta. `t` = SHA-256 di `f1`, `f2`, `f3`. Da `t` si ricava il codice a 6 cifre e, con HKDF-SHA256, una chiave AES-256-GCM per ogni verso. L'impegno in `f1` impedisce a chi si mette in mezzo di provare tante chiavi finché i due codici coincidono: ha un solo tentativo, una possibilità su un milione.

Da qui ogni cornice è cifrata (nonce = contatore, dati associati `cassaforte/transfer/1`) e inizia con un byte di tipo: `C` conferma, `X` annullato, `M` dimensione e SHA-256, `D` dati, `K` ricevuto, `E` rifiutato. L'archivio parte solo quando è arrivata la conferma da tutti e due i dispositivi.

## Cosa fa chi riceve
La scelta è di chi riceve, si fa insieme alla conferma del codice e non passa in rete.

- **Aggiungi solo le novità**: `merge.py` / `crypto/Merge.kt`. Master password, chiave di recupero e passkey restano quelle di chi riceve. Se l'archivio ricevuto ha un'altra master password, viene chiesta lì.
- **Sostituisci tutto**: l'archivio ricevuto prende il posto di quello attuale. Se la master password è la stessa l'app resta aperta, altrimenti si blocca e chiede quella dell'archivio ricevuto.

In tutti e due i casi l'archivio di prima resta in `cassaforte.vault.replaced`, ripristinabile dalla schermata di blocco (solo l'ultimo).

## Regole dell'unione
- Le voci si abbinano per id, poi per sito (dominio senza `www.`, oppure nome se non c'è un indirizzo). Gli account per id, poi per nome utente.
- Se la password è diversa vince quella cambiata per ultima. La data è nel campo `changed` dell'account, che cambia solo con utente o password; se manca (archivi delle versioni precedenti) si usa la data di modifica della voce.
- Nelle voci abbinate per id titolo, sito, note e categoria seguono la modifica più recente. In quelle abbinate per sito le note si aggiungono a quelle che ci sono.
- Le carte si abbinano per id o numero e vince la più recente.
- I codici di recupero si sommano; un codice usato su un dispositivo risulta usato.
- Una password vuota non ne cancella una esistente. Se non è chiaro quale account aggiornare, se ne aggiunge uno.

Limiti: una voce eliminata su un solo dispositivo ritorna con l'unione, perché le eliminazioni non vengono registrate. Le date vengono dall'orologio di ogni dispositivo: se uno è sbagliato può vincere la password sbagliata.
