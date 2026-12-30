# Replace the host build only in the pinned packages feed. The bootstrap
# ci-llvm archive has expired. Use the matching official release components.
# SHA-256 values from https://static.rust-lang.org/dist/2026-03-05/channel-rust-1.94.0.toml
RUST_COMPONENTS := rustc-1.94.0-x86_64-unknown-linux-gnu \
	cargo-1.94.0-x86_64-unknown-linux-gnu \
	rust-std-1.94.0-x86_64-unknown-linux-gnu \
	rust-std-1.94.0-aarch64-unknown-linux-musl

RUST_SHA256_rustc-1.94.0-x86_64-unknown-linux-gnu := 31a0d3ac9383dfdeb4fce86eeed5ade3230131c635264c0eab7252dbf235f28e
RUST_SHA256_cargo-1.94.0-x86_64-unknown-linux-gnu := 8e17624f3de39e079845bfb25ed15a042f4b50ceca78e37c56c4b9b15949b9f7
RUST_SHA256_rust-std-1.94.0-x86_64-unknown-linux-gnu := dd33653107c36e040082050d9e547e64dac5b456ba74069430d838c00c189a05
RUST_SHA256_rust-std-1.94.0-aarch64-unknown-linux-musl := 3513032b2953d795bd3ac1489de4e8174e72500a31b4e7d1b349a23ab78a7a7b

define Download/jz02-rust
  FILE:=$(component).tar.xz
  URL:=https://static.rust-lang.org/dist/2026-03-05
  HASH:=$(RUST_SHA256_$(component))
endef
$(foreach component,$(RUST_COMPONENTS),$(eval $(call Download,jz02-rust)))

define Host/Prepare
	test "$(RUSTC_HOST_ARCH)" = x86_64-unknown-linux-gnu
	test "$(RUSTC_TARGET_ARCH)" = aarch64-unknown-linux-musl
	$(foreach c,$(RUST_COMPONENTS),echo "$(RUST_SHA256_$(c))  $(DL_DIR)/$(c).tar.xz" | sha256sum -c - && ) true
	$(foreach c,$(RUST_COMPONENTS),tar -xJf "$(DL_DIR)/$(c).tar.xz" -C "$(HOST_BUILD_DIR)" && ) true
endef

Host/Configure := :
Host/Compile := :

define Host/Install
	$(foreach c,$(RUST_COMPONENTS),$(BASH) "$(HOST_BUILD_DIR)/$(c)/install.sh" --prefix="$(STAGING_DIR)/host" --disable-ldconfig && ) true
	$(STAGING_DIR)/host/bin/cargo --version
	$(STAGING_DIR)/host/bin/rustc --version
	echo '#[no_mangle] pub extern "C" fn check() -> u32 { 1 }' | \
		$(STAGING_DIR)/host/bin/rustc --target $(RUSTC_TARGET_ARCH) $(CARGO_RUSTFLAGS) \
		-C linker=$(TARGET_CC_NOCACHE) --crate-type cdylib -o $(HOST_BUILD_DIR)/check.so -
endef

$(eval $(call HostBuild))
$(eval $(call BuildPackage,rust))
