#!/usr/bin/env bash
# Nasadenie Google Ads MCP servera (googleads/google-ads-mcp v0.0.7) na Cloud Run – projekt mergado-preklad.
# Spúšťa sa v Google Cloud Shell. Tajomstvá sú iba v Secret Manageri (ads-mcp-oauth-secret, ads-mcp-jwt), nie tu.
# Opakované spustenie je bezpečné (čo existuje, preskočí).
set -u
P=mergado-preklad
R=us-central1
SA=google-ads-mcp@$P.iam.gserviceaccount.com
IMG=$R-docker.pkg.dev/$P/mcp-servers/google-ads-mcp:v0.0.7
BUCKET=$P-ads-mcp
CLIENT_ID=654237779160-5f82cq9qnqhllkranciosfiubgk12as6.apps.googleusercontent.com
URL=https://google-ads-mcp-654237779160.$R.run.app
gcloud config set project $P -q >/dev/null

echo "== image"
gcloud artifacts docker images describe $IMG -q >/dev/null 2>&1 && echo "image OK" || { echo "image chýba – staviam"; cd ~/gam && gcloud builds submit --tag $IMG . -q; cd ~; }

echo "== servisný účet, úložisko, tajomstvá"
gcloud iam service-accounts describe $SA -q >/dev/null 2>&1 || gcloud iam service-accounts create google-ads-mcp --display-name=GoogleAdsMCP -q
gcloud storage buckets describe gs://$BUCKET -q >/dev/null 2>&1 || gcloud storage buckets create gs://$BUCKET --location=$R -q
gcloud storage buckets add-iam-policy-binding gs://$BUCKET --member=serviceAccount:$SA --role=roles/storage.objectUser -q >/dev/null
gcloud secrets describe ads-mcp-jwt -q >/dev/null 2>&1 || python3 -c "import secrets;print(secrets.token_urlsafe(48),end='')" | gcloud secrets create ads-mcp-jwt --data-file=- -q
for s in ads-mcp-jwt ads-mcp-oauth-secret; do
  gcloud secrets add-iam-policy-binding $s --member=serviceAccount:$SA --role=roles/secretmanager.secretAccessor -q >/dev/null
done

echo "== env"
cat > ~/ads-mcp-env.yaml <<EOF
GOOGLE_CLOUD_PROJECT: "$P"
GOOGLE_ADS_MCP_OAUTH_CLIENT_ID: "$CLIENT_ID"
GOOGLE_ADS_MCP_BASE_URL: "$URL"
GOOGLE_ADS_MCP_ALLOWED_REDIRECT_URIS: "https://claude.ai/api/mcp/auth_callback,https://claude.com/api/mcp/auth_callback,http://localhost:*,http://127.0.0.1:*"
GOOGLE_ADS_MCP_STORAGE_TYPE: "filetree"
GOOGLE_ADS_MCP_STORAGE_PATH: "/data/oauth"
EOF

echo "== deploy"
gcloud run deploy google-ads-mcp --image $IMG --platform managed --region $R \
  --allow-unauthenticated --service-account $SA --max-instances 1 \
  --env-vars-file ~/ads-mcp-env.yaml \
  --set-secrets GOOGLE_ADS_MCP_OAUTH_CLIENT_SECRET=ads-mcp-oauth-secret:latest,GOOGLE_ADS_MCP_JWT_SIGNING_KEY=ads-mcp-jwt:latest \
  --add-volume name=data,type=cloud-storage,bucket=$BUCKET --add-volume-mount volume=data,mount-path=/data \
  --execution-environment gen2 -q

echo "== kontrola"
real=$(gcloud run services describe google-ads-mcp --region $R --format='value(status.url)')
echo "URL služby: $real (očakávaná $URL)"
curl -s -o /dev/null -w "well-known: %{http_code}\n" "$URL/.well-known/oauth-protected-resource/mcp"
curl -s -o /dev/null -w "mcp bez prihlásenia: %{http_code} (má byť 401)\n" -X POST "$URL/mcp"
echo HOTOVO
