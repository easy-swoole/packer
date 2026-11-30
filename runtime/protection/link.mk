# Compile against the headers and options of the selected cached PHP runtime.
$(PACKER_WORK)/loader.o: $(PACKER_LOADER) $(PACKER_WORK)/protected-index.inc $(dir $(PACKER_LOADER))../packer_internal.h
	$(CC) $(COMMON_FLAGS) $(PACKER_LOADER_FLAGS) $(CFLAGS_CLEAN) $(shell $(or $(PKG_CONFIG),pkg-config) --cflags libcrypto) -I$(PACKER_WORK) -c $< -o $@

crypto_libdir := $(shell $(or $(PKG_CONFIG),pkg-config) --variable=libdir libcrypto)
ifeq ($(wildcard $(crypto_libdir)/libcrypto.a),)
$(error Cannot find static libcrypto.a; install the OpenSSL development package and check PKG_CONFIG_PATH)
endif
EXTRA_LIBS := $(filter-out -lcrypto $(crypto_libdir)/libcrypto.a,$(EXTRA_LIBS)) $(crypto_libdir)/libcrypto.a
packer-link: $(PACKER_WORK)/loader.o
