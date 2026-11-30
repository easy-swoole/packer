.PHONY: packer-objects packer-link
packer-objects: $(PHP_GLOBAL_OBJS) $(PHP_BINARY_OBJS) $(PHP_CLI_OBJS)

ifeq ($(shell uname -s),Darwin)
EXTRA_LDFLAGS_PROGRAM += $(PACKER_OBJECTS)
# Prefer static archives for the non-system libraries in the sample configuration.
ifneq ($(filter -lssl,$(EXTRA_LIBS)),)
openssl_libdir := $(shell pkg-config --variable=libdir openssl)
EXTRA_LIBS := $(patsubst -lssl,$(openssl_libdir)/libssl.a,$(EXTRA_LIBS))
EXTRA_LIBS := $(patsubst -lcrypto,$(openssl_libdir)/libcrypto.a,$(EXTRA_LIBS))
endif
ifneq ($(filter -lpng16,$(EXTRA_LIBS)),)
png_libdir := $(shell pkg-config --variable=libdir libpng)
EXTRA_LIBS := $(patsubst -lpng16,$(png_libdir)/libpng16.a,$(EXTRA_LIBS))
endif
packer-link:
	$(BUILD_CLI)
else
# Use the C++ driver for C++ extensions. A missing static archive must fail the link.
packer-link:
	g++ -static -no-pie -s $(LDFLAGS) $(EXTRA_LDFLAGS_PROGRAM) $(PACKER_OBJECTS) \
	    $(PHP_GLOBAL_OBJS:.lo=.o) $(PHP_BINARY_OBJS:.lo=.o) $(PHP_CLI_OBJS:.lo=.o) \
	    -Wl,--start-group $(EXTRA_LIBS) $(ZEND_EXTRA_LIBS) -Wl,--end-group -o $(SAPI_CLI_PATH)
endif

# Use the compiler and target flags recorded by PHP configure for every object.
ifdef PACKER_WORK
$(PACKER_WORK)/main.o: $(dir $(lastword $(filter %/link.mk,$(MAKEFILE_LIST))))main.c
	$(CC) $(CPPFLAGS) $(CFLAGS_CLEAN) $(PACKER_MAIN_FLAGS) -c $< -o $@
$(PACKER_WORK)/%.o: $(PACKER_WORK)/%.c
	$(CC) $(CPPFLAGS) $(CFLAGS_CLEAN) -c $< -o $@
$(PACKER_WORK)/payload.o: $(PACKER_WORK)/payload.S
	cd "$(PACKER_WORK)" && $(CC) $(CPPFLAGS) $(CFLAGS_CLEAN) -c payload.S -o payload.o
endif
