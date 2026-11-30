# php-src normally links OPcache as a shared extension. Link its PIC objects into
# both the pack-time CLI and the delivered executable for this Darwin prototype.
PACKER_OPCACHE_OBJS = $(foreach obj,$(shared_objects_opcache),$(dir $(obj)).libs/$(notdir $(obj:.lo=.o)))
EXTRA_LDFLAGS_PROGRAM += $(PACKER_OPCACHE_OBJS)
packer-objects: $(shared_objects_opcache)
