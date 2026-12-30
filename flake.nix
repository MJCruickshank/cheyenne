{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = nixpkgs.lib.genAttrs [ "x86_64-linux" "aarch64-linux" ];
      project = (builtins.fromTOML (builtins.readFile ./pyproject.toml)).project;
      lock = builtins.fromTOML (builtins.readFile ./uv.lock);
    in {
      packages = systems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          python = pkgs.python3Packages;
          lockedWheel = name:
            let
              pin = pkgs.lib.findSingle (p: p.name == name) null null lock.package;
              wheel = builtins.head pin.wheels;
            in python.buildPythonPackage {
              pname = name;
              inherit (pin) version;
              format = "wheel";
              src = pkgs.fetchurl {
                inherit (wheel) url;
                sha256 = pkgs.lib.removePrefix "sha256:" wheel.hash;
              };
            };
          command = name: pkgs.writeShellScriptBin "cheyenne-${name}" ''
            exec ${self.packages.${system}.default}/bin/cheyenne ${name} "$@"
          '';
        in {
          default = python.buildPythonApplication {
            pname = project.name;
            inherit (project) version;
            src = self;
            pyproject = true;
            build-system = [ (lockedWheel "flit-core") ];
            dependencies = with python; [ pillow shapely tzdata websockets (lockedWheel "pyshp") ];
            makeWrapperArgs = [
              "--prefix" "PATH" ":" "${pkgs.openssl}/bin"
              "--set-default" "SSL_CERT_FILE" "${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt"
            ];
            postPatch = ''
              substituteInPlace sitrep/airspace.py \
                --replace-fail "'pdftotext'" "'${pkgs.poppler-utils}/bin/pdftotext'"
              export CHEYENNE_PACKAGE_FILES="$(find . -type f -printf '%P\n' | sort)"
            '';
            doInstallCheck = true;
            installCheckPhase = ''
              cd "$TMPDIR"
              export HOME="$TMPDIR"
              "$out/bin/cheyenne" --help
              "$out/bin/cheyenne" world --help
              "$out/bin/cheyenne" publish --offline --region jamaica --output map
              test -s map/data/latest.json
            '';
            meta.mainProgram = "cheyenne";
          };
          board = self.packages.${system}.default;
          world = command "world";
          publish = command "publish";
          podman = pkgs.writeShellScriptBin "cheyenne-podman" ''
            if [ "$#" -gt 1 ]; then echo "Select one task." >&2; exit 1; fi
            cd ${self}
            case "''${1-world}" in
              dev|world|world-offline|world-reset|test|browser|desktop-test) ;;
              *) echo "Use a checkout and Make for tasks that write files." >&2; exit 1 ;;
            esac
            exec ${pkgs.gnumake}/bin/make BACKEND=podman "''${1-world}"
          '';
        });
      devShells = systems (system:
        let pkgs = nixpkgs.legacyPackages.${system};
        in {
          default = pkgs.mkShellNoCC {
            packages = [ pkgs.gnumake pkgs.gitMinimal ];
            BACKEND = "podman";
          };
        });
    };
}
