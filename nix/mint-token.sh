trap '[ $? = 0 ] || echo mint-failed' EXIT

key=$HOME/.config/backlog-agent-minter/app.pem
app_id=5969121
account=jakob1379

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
token=$(api -X POST "https://api.github.com/app/installations/$installation/access_tokens" | jq -er .token)
echo "$token"
