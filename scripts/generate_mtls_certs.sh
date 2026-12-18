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

echo "generated mTLS certificates in $CERT_DIR"
