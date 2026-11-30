	/* The caller has already applied PHP's normal path argument validation. */
	if (filename_len >= sizeof("app://") - 1 &&
			memcmp(filename, "app://", sizeof("app://") - 1) == 0) {
		zend_class_entry *bundle = zend_hash_str_find_ptr(EG(class_table), ZEND_STRL("packerruntime\\bundle"));
		zend_function *resolve = bundle
			? zend_hash_str_find_ptr(&bundle->function_table, ZEND_STRL("realpath")) : NULL;
		if (!resolve) {
			RETURN_FALSE;
		}
		zval uri;
		ZVAL_STRINGL(&uri, filename, filename_len);
		zend_call_known_function(resolve, NULL, bundle, return_value, 1, &uri, NULL);
		zval_ptr_dtor(&uri);
		return;
	}
