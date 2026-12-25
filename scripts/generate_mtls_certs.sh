#!/usr/bin/env bash
set -euo pipefail

CERT_DIR="${CERT_DIR:-local_secrets/certs}"
mkdir -p "$CERT_DIR"

openssl genrsa -out "$CERT_DIR/ca.key" 4096
openssl req -x509 -new -nodes -key "$CERT_DIR/ca.key" -sha256 -days 3650 \
  -subj "/C=BD/O=Arbor Guardian/CN=Arbor Guardian Local Root CA" \
  -out "$CERT_DIR/ca.crt"

openssl genrsa -out "$CERT_DIR/server.key" 2048
openssl req -new -key "$CERT_DIR/server.key" \
  -subj "/C=BD/O=Arbor Guardian/CN=envoy" \
  -out "$CERT_DIR/server.csr"

cat > "$CERT_DIR/server_ext.cnf" <<'CNF'
subjectAltName = DNS:mosquitto,DNS:envoy,DNS:localhost,IP:127.0.0.1
extendedKeyUsage = serverAuth
CNF

openssl x509 -req -in "$CERT_DIR/server.csr" \
  -CA "$CERT_DIR/ca.crt" -CAkey "$CERT_DIR/ca.key" -CAcreateserial \
  -days 825 -sha256 -extfile "$CERT_DIR/server_ext.cnf" \
  -out "$CERT_DIR/server.crt"

openssl genrsa -out "$CERT_DIR/client.key" 2048
openssl req -new -key "$CERT_DIR/client.key" \
  -subj "/C=BD/O=Arbor Guardian/CN=esp32s3-dhaka-bed-001" \
  -out "$CERT_DIR/client.csr"

openssl x509 -req -in "$CERT_DIR/client.csr" \
  -CA "$CERT_DIR/ca.crt" -CAkey "$CERT_DIR/ca.key" -CAcreateserial \
  -days 825 -sha256 -out "$CERT_DIR/client.crt"

openssl ecparam -name prime256v1 -genkey -noout -out "$CERT_DIR/gate_ecdsa_priv.pem"
openssl ec -in "$CERT_DIR/gate_ecdsa_priv.pem" -pubout -out "$CERT_DIR/gate_ecdsa_pub.pem"

rm -f "$CERT_DIR/server.csr" "$CERT_DIR/client.csr" "$CERT_DIR/server_ext.cnf"
chmod 600 "$CERT_DIR/ca.key" "$CERT_DIR/server.key" "$CERT_DIR/client.key" "$CERT_DIR/gate_ecdsa_priv.pem"
chmod 644 "$CERT_DIR/ca.crt" "$CERT_DIR/server.crt" "$CERT_DIR/client.crt"

if [ "${TEST_CERTS:-0}" = "1" ]; then
  openssl genrsa -out "$CERT_DIR/rogue_ca.key" 2048
  openssl req -x509 -new -nodes -key "$CERT_DIR/rogue_ca.key" -sha256 -days 3650 \
    -subj "/C=BD/O=Rogue/CN=Rogue Test CA" -out "$CERT_DIR/rogue_ca.crt"
  openssl genrsa -out "$CERT_DIR/client_wrongca.key" 2048
  openssl req -new -key "$CERT_DIR/client_wrongca.key" \
    -subj "/C=BD/O=Arbor Guardian/CN=rogue-client" -out "$CERT_DIR/client_wrongca.csr"
  openssl x509 -req -in "$CERT_DIR/client_wrongca.csr" \
    -CA "$CERT_DIR/rogue_ca.crt" -CAkey "$CERT_DIR/rogue_ca.key" -CAcreateserial \
    -days 825 -sha256 -out "$CERT_DIR/client_wrongca.crt"

  mkdir -p "$CERT_DIR/ca_db"
  touch "$CERT_DIR/ca_db/index.txt"
  echo 01 > "$CERT_DIR/ca_db/serial"
  cat > "$CERT_DIR/ca.cnf" <<CNF
[ca]
default_ca = CA_default
[CA_default]
dir = $CERT_DIR/ca_db
database = \$dir/index.txt
serial = \$dir/serial
new_certs_dir = \$dir
certificate = $CERT_DIR/ca.crt
private_key = $CERT_DIR/ca.key
default_md = sha256
policy = policy_any
email_in_dn = no
[policy_any]
commonName = supplied
CNF
  openssl genrsa -out "$CERT_DIR/client_expired.key" 2048
  openssl req -new -key "$CERT_DIR/client_expired.key" \
    -subj "/C=BD/O=Arbor Guardian/CN=expired-client" -out "$CERT_DIR/client_expired.csr"
  openssl ca -batch -config "$CERT_DIR/ca.cnf" \
    -startdate 20200101000000Z -enddate 20200102000000Z \
    -in "$CERT_DIR/client_expired.csr" -out "$CERT_DIR/client_expired.crt"

  rm -f "$CERT_DIR/client_wrongca.csr" "$CERT_DIR/client_expired.csr"
  chmod 600 "$CERT_DIR/rogue_ca.key" "$CERT_DIR/client_wrongca.key" "$CERT_DIR/client_expired.key"
  chmod 644 "$CERT_DIR/rogue_ca.crt" "$CERT_DIR/client_wrongca.crt" "$CERT_DIR/client_expired.crt"
fi

echo "generated mTLS certificates in $CERT_DIR"
