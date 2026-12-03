{
  description = "FT5DR simulator: the radio's real firmware on emulated CPUs";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

  outputs = { self, nixpkgs }:
    let
      lib = nixpkgs.lib;
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: lib.genAttrs systems (system: f system nixpkgs.legacyPackages.${system});

      # Source for the package: the checkout minus anything built or scratch.
      src = lib.cleanSourceWith {
        name = "ft5dr-sim-source";
        src = ./.;
        filter = path: type:
          let
            rel = lib.removePrefix (toString ./. + "/") (toString path);
            base = baseNameOf path;
          in
          !(
            base == "__pycache__"
            || base == "result" || lib.hasPrefix "result-" base
            || base == ".git" || base == ".jj"
            || lib.hasSuffix ".so" base || lib.hasSuffix ".o" base
            || lib.hasSuffix ".pyc" base || lib.hasSuffix ".pdf" base
            || builtins.elem rel [
              "work" "state" "nix" "flake.nix" "flake.lock"
              "main/h8sx/core_gen.c" "sub/rx/gen" "main/nvram.bin"
              "ft5dr-firmware/extracted" "ft5dr-firmware/res" "ft5dr-firmware/tools"
            ]
          );
      };

      mkSim = pkgs:
        let python = pkgs.python3.withPackages (p: [ p.numpy p.pillow ]);
        in pkgs.stdenv.mkDerivation {
          pname = "ft5dr-sim";
          version = "0.1";
          inherit src;
          nativeBuildInputs = [ python pkgs.makeWrapper ];
          enableParallelBuilding = true;
          installPhase = ''
            runHook preInstall
            share=$out/share/ft5dr-sim
            mkdir -p $share $out/bin
            cp -r . $share/
            ${python}/bin/python3 -m compileall -q --invalidation-mode unchecked-hash $share
            makeWrapper ${python}/bin/python3 $out/bin/ft5dr-web --add-flags $share/system/web/server.py \
              --prefix PATH : ${lib.makeBinPath [ pkgs.dosfstools pkgs.mtools ]}
            makeWrapper ${python}/bin/python3 $out/bin/ft5dr-cosim --add-flags $share/system/cosim.py
            runHook postInstall
          '';
          meta.mainProgram = "ft5dr-web";
        };

      binutils = pkgs: {
        h8-binutils = pkgs.callPackage ./nix/cross-binutils.nix { target = "h8300-elf"; };
        rx-binutils = pkgs.callPackage ./nix/cross-binutils.nix { target = "rx-elf"; };
      };
    in
    {
      packages = forAllSystems (system: pkgs: binutils pkgs // rec {
        ft5dr-sim = mkSim pkgs;
        default = ft5dr-sim;
      });

      apps = forAllSystems (system: pkgs:
        let
          app = name: description: {
            type = "app";
            program = "${self.packages.${system}.default}/bin/${name}";
            meta = { inherit description; };
          };
        in
        rec {
          web = app "ft5dr-web" "Web front panel for the simulated radio";
          cosim = app "ft5dr-cosim" "Command-line run of the simulated radio";
          default = web;
        });

      devShells = forAllSystems (system: pkgs: {
        default = pkgs.mkShell {
          packages = [
            pkgs.gcc
            pkgs.gnumake
            pkgs.dosfstools
            pkgs.mtools
            pkgs.poppler-utils
            pkgs.nodejs
            (pkgs.python3.withPackages (p: [ p.unicorn p.numpy p.pillow p.capstone p.pyusb ]))
          ] ++ builtins.attrValues (binutils pkgs);
        };
      });
    };
}
