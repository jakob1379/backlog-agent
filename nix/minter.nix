self:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.backlog-agent-minter;
  tokenFile = "${config.users.users.${cfg.user}.home}/.config/backlog-agent/gh-token";
in
{
  options.services.backlog-agent-minter = {
    enable = lib.mkEnableOption "the backlog-agent GitHub App token minter";
    user = lib.mkOption {
      type = lib.types.str;
      description = "The user the agent runs as; it owns the token file.";
    };
  };

  config = lib.mkIf cfg.enable {
    systemd.services.backlog-agent-minter = {
      description = "Mint a GitHub App installation token for backlog-agent";
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];
      serviceConfig = {
        Type = "oneshot";
        LoadCredentialEncrypted = "backlog-agent-app.pem";
        ExecStart = lib.escapeShellArgs [
          (lib.getExe self.packages.${pkgs.stdenv.hostPlatform.system}.mint-token)
          "5969121"
          "jakob1379"
          tokenFile
          cfg.user
        ];
        Restart = "on-failure";
        RestartSec = "1min";
        PrivateTmp = true;
        ProtectSystem = "strict";
        ReadWritePaths = [ (dirOf tokenFile) ];
      };
    };

    systemd.timers.backlog-agent-minter = {
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnBootSec = "1min";
        OnCalendar = "*:0/30";
      };
    };
  };
}
