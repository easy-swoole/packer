/* Included in PHP 8.4.28's zend_file_cache.c to reuse its private relocation code.
 * The input is an authenticated image produced by the matching build of PHP. */
zend_op_array *packer_restore_opcodes(zend_string *uri, const unsigned char *image, size_t length)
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

    void *buf = zend_arena_alloc(&CG(arena), size);
    memcpy(buf, payload, size);
    zend_persistent_script *script = (zend_persistent_script *)((char *)buf + header.script_offset);
    script->corrupted = true; /* restore into request memory, as in OPcache's file loader */
    ZCG(mem) = (char *)buf + header.mem_size;
    zend_file_cache_unserialize(script, buf);
    script->corrupted = false;
    if (!zend_string_equals(uri, script->script.filename)) {
        goto invalid;
    }
    extern zend_op_array *packer_activate_script(zend_persistent_script *);
    return packer_activate_script(script);

invalid:
    zend_throw_error(NULL, "Invalid or incompatible embedded opcodes for %s", ZSTR_VAL(uri));
    return NULL;
}
