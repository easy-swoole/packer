# Compile against the headers and options of the selected cached PHP runtime.
$(PACKER_WORK)/loader.o: $(PACKER_LOADER) $(PACKER_WORK)/protected-index.inc
	$(CC) $(COMMON_FLAGS) $(PACKER_LOADER_FLAGS) $(CFLAGS_CLEAN) $(shell pkg-config --cflags libcrypto) -I$(PACKER_WORK) -c $< -o $@

EXTRA_LIBS += $(shell pkg-config --variable=libdir libcrypto)/libcrypto.a
packer-link: $(PACKER_WORK)/loader.o
