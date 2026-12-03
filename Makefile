# Build the two CPU cores in the tree.  Run inside the dev shell: nix develop -c make
all:
	$(MAKE) -C main/h8sx
	$(MAKE) -C sub/rx
clean:
	$(MAKE) -C main/h8sx clean
	$(MAKE) -C sub/rx clean
.PHONY: all clean
