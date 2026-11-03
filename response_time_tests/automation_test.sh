#!/bin/bash

# Configuration Variables
# Possible options: loud_callgsheet_crimson.so  loud_callgsheet_debug_crimson.so  silent_callgsheet_crimson.so  silent_callgsheet_debug_crimson.so
# debug_off_silent_off_telegram.so debug_on_silent_off_telegram.so debug_off_silent_on_telegram.so debug_on_silent_on_telegram.so
EXTENSION_TO_TEST="$1"
EXPERIMENT="$2"
CONTAINER_NAME="response_time_tests-crimson-1"
OUTPUT_FILE=output
CSV_FILE="${OUTPUT_FILE}/${EXTENSION_TO_TEST}_test_results_${EXPERIMENT}.csv"
ITERATIONS=100

# f) Initialize the CSV file with headers (added "duration" column)
echo "index,time,success,duration" > "$CSV_FILE"

echo "Starting $ITERATIONS iterations of extension testing..."

for i in $(seq 1 $ITERATIONS); do
    echo "--- Iteration $i ---"

    # a) Spawn an Apache2 webserver docker container
    # Running in detached mode (-d) and mapping port 8080 to 80
    # docker run -d --name "$CONTAINER_NAME" -p "$PORT":80 "$IMAGE_NAME" > /dev/null
    docker compose -f compose.test.yml up -d > /dev/null
    
    # Wait a moment for Apache to fully initialize
    sleep 2

    # b) Insert the PHP extension in php.ini
    # Note: Adjust the path to php.ini depending on your specific OS/Base Image. 
    # (e.g., Ubuntu/Debian is often /etc/php/8.x/apache2/php.ini, official PHP image is /usr/local/etc/php/php.ini)
    docker exec "$CONTAINER_NAME" sh -c "echo \"extension=/tmp/extensions/${EXTENSION_TO_TEST}\" >> /etc/php/8.3/apache2/php.ini"
    # Also copy test.php into /var/www/html
    docker exec "$CONTAINER_NAME" sh -c "cp /tmp/extensions/test.php /var/www/html"

    # c) Soft restart the webserver
    # 'apachectl graceful' sends a SIGUSR1 to reload configurations without aborting open connections
    docker exec "$CONTAINER_NAME" apachectl graceful
    
    # Give Apache a moment to process the soft restart and load the extension
    sleep 2

    # d) Test whether webserver restarts successfully by curling localhost
    # -s (silent), -f (fail silently on HTTP errors), --max-time 20 (timeout after 20s)
    # We output the body to a temp file, and extract the precise duration to $DURATION
    TMP_CURL_OUT="$OUTPUT_FILE/curl_temp_output_$i.txt"
    DURATION=$(curl -s -f --max-time 30 -w "%{time_total}" -o "$TMP_CURL_OUT" "http://localhost/test.php?test=hello" -H "Cookie: EXEC=ZGF0ZQ")

    # Check if grep finds the target string inside the temporary output file
    if grep -q "Modified file_get_contents!" "$TMP_CURL_OUT" 2>/dev/null; then
        SUCCESS=1
        echo "Result: Success (1) - Time taken: ${DURATION}s"
    else
        SUCCESS=0
        echo "Result: Failed/Crashed (0) - Time taken: ${DURATION}s"
        
        # Optional: You can uncomment the line below to dump logs for debugging bad extensions
        # docker logs "$CONTAINER_NAME" > "crash_log_${i}.txt" 2>&1
    fi
    
    # Clean up the temporary curl output file
    rm -f "$TMP_CURL_OUT"

    # Get current time (ISO 8601 format)
    CURRENT_TIME=$(date +"%Y-%m-%d %H:%M:%S")

    # Store the result in a CSV file. Include index, time, success(1/0), and duration
    echo "$i,\"$CURRENT_TIME\",$SUCCESS,$DURATION" >> "$CSV_FILE"

    # e) Delete the docker container
    #docker rm -f "$CONTAINER_NAME" > /dev/null
    docker compose -f compose.test.yml down

    # Brief pause to ensure the OS releases the port before the next loop
    sleep 1
done

echo "Testing complete! Results saved to $CSV_FILE."
