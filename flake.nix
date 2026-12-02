{
  description = "gitfurl application, native decoders and development shells";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (s: f nixpkgs.legacyPackages.${s});
      python = pkgs: pkgs.python3.withPackages (ps: [ ps.tkinter ps.pytest ]);
    in {
      # The optional native decoder module (gitfurl._codecs: the cm and rolz stages), built with maturin
      # from native/gitfurl-codecs; crates come from its Cargo.lock.
      packages = forAll (pkgs: rec {
        codecs = pkgs.python3Packages.buildPythonPackage {
          pname = "gitfurl-codecs";
          version = "0.1.0";
          src = ./native/gitfurl-codecs;
          pyproject = true;
          cargoDeps = pkgs.rustPlatform.importCargoLock {
            lockFile = ./native/gitfurl-codecs/Cargo.lock;
          };
          nativeBuildInputs = with pkgs.rustPlatform; [ cargoSetupHook maturinBuildHook ];
          doCheck = false; # the Rust tests run in the native dev shell and in CI
        };
        gitfurl = pkgs.python3Packages.buildPythonApplication {
          pname = "gitfurl";
          version = (builtins.fromTOML (builtins.readFile ./pyproject.toml)).project.version;
          src = pkgs.lib.cleanSource ./.;
          pyproject = true;
          build-system = [ pkgs.python3Packages.setuptools ];
          # The booklet window (the default) needs PySide6; nixpkgs builds the whole of it,
          # where pyproject asks only for its Essentials wheel, so that name is dropped from
          # the runtime check.
          dependencies = [ pkgs.python3Packages.tkinter pkgs.python3Packages.pyside6 ];
          pythonRemoveDeps = [ "PySide6-Essentials" ];
          nativeBuildInputs = [ pkgs.copyDesktopItems ];

          # The decoder wheel shares the gitfurl namespace. A separate entry on
          # PYTHONPATH cannot extend the application's regular Python package.
          postInstall = ''
            cp ${codecs}/${pkgs.python3.sitePackages}/gitfurl/_codecs*.so \
              "$out/${pkgs.python3.sitePackages}/gitfurl/"
            cp ${codecs}/${pkgs.python3.sitePackages}/gitfurl/_codecs.pyi \
              "$out/${pkgs.python3.sitePackages}/gitfurl/"
            install -Dm644 assets/icon-256.png "$out/share/icons/hicolor/256x256/apps/gitfurl.png"
            install -Dm644 assets/icon.svg "$out/share/icons/hicolor/scalable/apps/gitfurl.svg"
            install -Dm644 THIRD_PARTY.md "$out/share/doc/gitfurl/THIRD_PARTY.md"
          '';
          desktopItems = [ (pkgs.makeDesktopItem {
            name = "gitfurl";
            desktopName = "gitfurl";
            comment = "Run a Windows installer you already have in a Wine or Proton prefix";
            exec = "gitfurl";
            icon = "gitfurl";
            startupWMClass = "Gitfurl";
            categories = [ "Utility" ];
          }) ];

          # The full suite (including GUI tests) is run upstream in CI.
          doCheck = false;
          pythonImportsCheck = [ "gitfurl" "gitfurl._codecs" "tkinter" "PySide6.QtWidgets" "PySide6.QtSvg" ];
          meta = {
            description = "Run user-supplied Windows installers on Linux";
            homepage = "https://github.com/undecuple/gitfurl";
            license = pkgs.lib.licenses.gpl3Plus;
            mainProgram = "gitfurl";
            platforms = pkgs.lib.platforms.linux;
          };
        };
        default = gitfurl;
      });
      apps = forAll (pkgs: rec {
        gitfurl = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.gitfurl}/bin/gitfurl";
          meta.description = "Run user-supplied Windows installers on Linux";
        };
        default = gitfurl;
      });
      checks = forAll (pkgs: {
        application = pkgs.runCommand "gitfurl-package-smoke" {
          nativeBuildInputs = [ self.packages.${pkgs.stdenv.hostPlatform.system}.gitfurl ];
        } ''
          export HOME="$TMPDIR"
          gitfurl cli doctor > report
          for d in cm rolz tor grzip mpz bz3; do
            grep -Eq "^native decoders: (.*, )?$d(, .*)?\$" report || { echo "the native module is not in the program ($d missing)"; exit 1; }
          done
          test -f ${self.packages.${pkgs.stdenv.hostPlatform.system}.gitfurl}/share/applications/gitfurl.desktop
          test -f ${self.packages.${pkgs.stdenv.hostPlatform.system}.gitfurl}/share/icons/hicolor/256x256/apps/gitfurl.png
          touch "$out"
        '';
      });
      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [ (python pkgs) ruff bubblewrap xvfb-run xorg-server xwd ];
        };
        # Adds Rust and maturin, to build the native decoder module (tools/build_codecs.sh).
        native = pkgs.mkShell {
          packages = with pkgs; [ (python pkgs) ruff xvfb-run xorg-server cargo rustc clippy rustfmt maturin ];
        };
        # The booklet window (Qt Widgets, PySide6), for its tests; they run offscreen. The default
        # Python's PySide6 comes from the binary cache (Python 3.12's builds QtWebEngine).
        qt = pkgs.mkShell {
          packages = with pkgs; [
            (python3.withPackages (ps: [ ps.tkinter ps.pytest ps.pyside6 ]))
            ruff
          ];
          QT_QPA_PLATFORM = "offscreen";
        };
        # Adds Wine. Large download; only for running an installer by hand.
        wine = pkgs.mkShell {
          packages = with pkgs; [ (python pkgs) ruff bubblewrap xvfb-run xorg-server xwininfo xdotool wineWow64Packages.stable ];
        };
      });
    };
}
