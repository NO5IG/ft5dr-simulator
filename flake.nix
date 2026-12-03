{
  description = "FT5DR simulator: the radio's real firmware on emulated CPUs";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

  outputs = { self, nixpkgs }:
    let
      lib = nixpkgs.lib;
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: lib.genAttrs systems (system: f system nixpkgs.legacyPackages.${system});

      binutils = pkgs: {
        h8-binutils = pkgs.callPackage ./nix/cross-binutils.nix { target = "h8300-elf"; };
        rx-binutils = pkgs.callPackage ./nix/cross-binutils.nix { target = "rx-elf"; };
      };
    in
    {
      packages = forAllSystems (system: pkgs: binutils pkgs);

      devShells = forAllSystems (system: pkgs: {
        default = pkgs.mkShell {
          packages = [
            pkgs.gcc
            pkgs.gnumake
            pkgs.dosfstools
            pkgs.mtools
            pkgs.poppler-utils
            (pkgs.python3.withPackages (p: [ p.unicorn p.numpy p.pillow p.capstone ]))
          ] ++ builtins.attrValues (binutils pkgs);
        };
      });
    };
}
