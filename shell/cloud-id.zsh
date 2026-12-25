# cloud-id shell helpers. Source from ~/.zshrc:
#   source ~/.local/share/cloud-id/cloud-id.zsh
#
# Everything here is per-terminal (environment variables only). Nothing changes
# the global gcloud "active config", so two terminals can use different identities.

# awsuse <profile>  : select an AWS profile for this shell, log in if needed
awsuse() {
  if [[ -z $1 ]]; then
    echo "usage: awsuse <profile>"; aws configure list-profiles; return 1
  fi
  unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_DEFAULT_PROFILE
  export AWS_PROFILE=$1
  local out
  out=$(aws sts get-caller-identity --query Arn --output text 2>&1 </dev/null)
  if [[ $? -ne 0 ]]; then
    if [[ $out == *InvalidClientTokenId* ]]; then
      echo "AWS[$1]: key is dead (InvalidClientTokenId). Not selecting it."; unset AWS_PROFILE; return 1
    elif [[ ${CLOUD_ID_REMOTE:-${SSH_CONNECTION:-0}} != 0 ]]; then
      # no local browser: cloud-id picks a device-code/paste login and prints clickable links
      cloud-id refresh "aws:$1" || { unset AWS_PROFILE; return 1; }
    elif [[ -n $(aws configure get login_session --profile "$1" 2>/dev/null) ]]; then
      aws login --profile "$1"
    else
      echo "AWS[$1]: logging in via SSO..."; aws sso login --profile "$1" || { unset AWS_PROFILE; return 1; }
    fi
    out=$(aws sts get-caller-identity --query Arn --output text 2>&1 </dev/null)
  fi
  echo "AWS -> $1 : $out"
  [[ $out == *:root ]] && echo "!! this is the ROOT user"
  return 0
}

# awsoff : drop the per-shell AWS selection
awsoff() { unset AWS_PROFILE AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN; echo "AWS selection cleared"; }

# gcpuse <config> : select a gcloud configuration for this shell only,
# and the matching ADC file if one was saved with `cloud-id adc-save <config>`
gcpuse() {
  if [[ -z $1 ]]; then
    echo "usage: gcpuse <config>"; gcloud config configurations list; return 1
  fi
  if ! gcloud config configurations list --format='value(name)' | grep -qx "$1"; then
    echo "no gcloud configuration named '$1'"; gcloud config configurations list; return 1
  fi
  export CLOUDSDK_ACTIVE_CONFIG_NAME=$1
  local adc="${CLOUDSDK_CONFIG:-$HOME/.config/gcloud}/adc/$1.json"
  if [[ -f $adc ]]; then
    export GOOGLE_APPLICATION_CREDENTIALS=$adc
    echo "ADC -> $adc"
  else
    unset GOOGLE_APPLICATION_CREDENTIALS
    echo "ADC -> global file (same identity; quota/billing follows the project below)"
  fi
  local proj; proj=$(gcloud config get-value project 2>/dev/null)
  # Quota/billing follows the project of the chosen config (billing is separate per organization).
  if [[ -n $proj ]]; then
    export GOOGLE_CLOUD_QUOTA_PROJECT=$proj
  else
    unset GOOGLE_CLOUD_QUOTA_PROJECT
  fi
  echo "GCP -> $1 : $(gcloud config get-value account 2>/dev/null) / ${proj:-(no project)}  [quota/billing: ${proj:-ADC file default}]"
}

# gcpoff : drop the per-shell GCP selection
gcpoff() { unset CLOUDSDK_ACTIVE_CONFIG_NAME GOOGLE_APPLICATION_CREDENTIALS GOOGLE_CLOUD_QUOTA_PROJECT; echo "GCP selection cleared"; }

# okduse <alias|context> : select an OKD/OpenShift identity for this shell only.
# Prepends a secret-free override kubeconfig that sets just current-context, so the
# global current-context in ~/.kube/config is never touched (oc/kubectl have no
# per-shell context variable). Refuses an expired login or a break-glass identity.
okduse() {
  if [[ -z $1 ]]; then
    echo "usage: okduse <alias|context>"; cloud-id okd; return 1
  fi
  local kc; kc=$(cloud-id okd-env "$1") || return 1
  [[ -z $_CLOUD_ID_KUBECONFIG_ORIG ]] && export _CLOUD_ID_KUBECONFIG_ORIG="${KUBECONFIG-__unset__}"
  export KUBECONFIG=$kc
  export OKD_SELECTED=$1
  export HELM_KUBECONTEXT; HELM_KUBECONTEXT=$(oc config current-context)
  export KUBE_CTX=$HELM_KUBECONTEXT
  echo "OKD -> $1 : $(oc whoami 2>/dev/null) @ $(oc whoami --show-server 2>/dev/null)  [context: $HELM_KUBECONTEXT]"
}

# okdoff : drop the per-shell OKD selection and restore the previous KUBECONFIG
okdoff() {
  if [[ -n $_CLOUD_ID_KUBECONFIG_ORIG ]]; then
    if [[ $_CLOUD_ID_KUBECONFIG_ORIG == __unset__ ]]; then unset KUBECONFIG
    else export KUBECONFIG=$_CLOUD_ID_KUBECONFIG_ORIG; fi
  fi
  unset _CLOUD_ID_KUBECONFIG_ORIG OKD_SELECTED HELM_KUBECONTEXT KUBE_CTX
  echo "OKD selection cleared"
}

# ociuse <profile> : select an OCI profile for this shell only (OCI_CLI_PROFILE, plus
# OCI_CLI_AUTH=security_token for session profiles). Refuses an expired login or a
# break-glass profile; for an expired session run `cloud-id refresh oci:<profile>` first.
ociuse() {
  if [[ -z $1 ]]; then
    echo "usage: ociuse <profile>"; cloud-id oci; return 1
  fi
  local lines; lines=$(cloud-id oci-env "$1") || return 1
  eval "$lines"
  export OCI_SELECTED=$1
  echo "OCI -> $1 : ${OCI_CLI_AUTH:-api-key} auth  [profile: $OCI_CLI_PROFILE]"
}

# ocioff : drop the per-shell OCI selection
ocioff() { unset OCI_CLI_PROFILE OCI_CLI_AUTH OCI_SELECTED; echo "OCI selection cleared"; }

# cloud_prompt_info : cheap (no network) text for your prompt, e.g.
#   RPROMPT='$(cloud_prompt_info)'    (needs: setopt prompt_subst)
cloud_prompt_info() {
  local s=""
  [[ -n $AWS_PROFILE ]] && s+="aws:$AWS_PROFILE "
  [[ -n $CLOUDSDK_ACTIVE_CONFIG_NAME ]] && s+="gcp:$CLOUDSDK_ACTIVE_CONFIG_NAME "
  [[ -n $OKD_SELECTED ]] && s+="okd:$OKD_SELECTED "
  [[ -n $OCI_CLI_PROFILE ]] && s+="oci:$OCI_CLI_PROFILE"
  print -r -- "${s% }"
}
