/* Included in PHP 8.4.28's zend_file_cache.c to reuse its private relocation code.
 * The input is an authenticated image produced by the matching build of PHP. */
zend_op_array *packer_restore_opcodes(zend_string *uri, const unsigned char *image, size_t length, void **verified)
{
    zend_file_cache_metainfo header;
    if (!accel_startup_ok || length < sizeof(header)) {
        goto invalid;
    }
    memcpy(&header, image, sizeof(header));
    const size_t size = length - sizeof(header);
    const unsigned char *payload = image + sizeof(header);
    if (memcmp(header.magic, "OPCACHE", 8) || memcmp(header.system_id, zend_system_id, 32) ||
        header.mem_size > size || header.str_size != size - header.mem_size ||
        header.mem_size < sizeof(zend_persistent_script) ||
        header.script_offset > header.mem_size - sizeof(zend_persistent_script) ||
        header.script_offset % ZEND_MM_ALIGNMENT ||
        zend_adler32(ADLER32_INIT, payload, size) != header.checksum) {
        goto invalid;
    }

    void *checkpoint = zend_arena_checkpoint(CG(arena));
    /* Match the file-cache loader's alignment for SSE2/AVX builds. */
#if defined(__AVX__) || defined(__SSE2__)
    void *storage = zend_arena_alloc(&CG(arena), size + 63);
    void *buf = (void *)(((uintptr_t)storage + 63) & ~(uintptr_t)63);
#else
    void *buf = zend_arena_alloc(&CG(arena), size);
#endif
    memcpy(buf, payload, size);
    /* The same OPcache installer used by filesystem cache hits owns the filename
     * and handles relocation, locking, immutable scripts and forked workers. */
    HANDLE_BLOCK_INTERRUPTIONS();
    SHM_UNPROTECT();
    zend_persistent_script *script = zend_file_cache_install_image(uri, estrdup(ZSTR_VAL(uri)),
                                                                  header, buf, checkpoint, true);
    SHM_PROTECT();
    HANDLE_UNBLOCK_INTERRUPTIONS();
    if (!script) {
        zend_throw_error(NULL, "OPcache shared storage unavailable for %s; check cache capacity or pending restart", ZSTR_VAL(uri));
        return NULL;
    }
    if (!zend_string_equals(uri, script->script.filename)) {
        goto invalid;
    }
    extern zend_op_array *packer_activate_script(zend_persistent_script *);
    *verified = script;
    return packer_activate_script(script);

invalid:
    zend_throw_error(NULL, "Invalid or incompatible embedded opcodes for %s", ZSTR_VAL(uri));
    return NULL;
}
