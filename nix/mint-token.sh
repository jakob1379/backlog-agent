app_id=$1 account=$2 out=$3 user=$4
key=${CREDENTIALS_DIRECTORY:?run under systemd with LoadCredentialEncrypted=backlog-agent-app.pem}/backlog-agent-app.pem

b64url() { openssl base64 -A | tr '+/' '-_' | tr -d '='; }

now=$(date +%s)
header=$(printf '{"alg":"RS256","typ":"JWT"}' | b64url)
claims=$(printf '{"iat":%d,"exp":%d,"iss":"%s"}' "$((now - 60))" "$((now + 540))" "$app_id" | b64url)
signature=$(printf '%s.%s' "$header" "$claims" | openssl dgst -sha256 -sign "$key" | b64url)

api() {
  curl -fsS \
    -H "Authorization: Bearer $header.$claims.$signature" \
    -H 'Accept: application/vnd.github+json' \
    "$@"
}

installation=$(api https://api.github.com/app/installations |
  jq -er --arg account "$account" '.[] | select(.account.login == $account) | .id')

tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
api -X POST "https://api.github.com/app/installations/$installation/access_tokens" | jq -er .token >"$tmp"
install -o "$user" -m 600 "$tmp" "$out.new"
mv -f "$out.new" "$out"
