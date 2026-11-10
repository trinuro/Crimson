FROM ubuntu:24.04

RUN apt-get update && apt-get upgrade -y && apt-get install -y apache2 php libapache2-mod-php 
RUN apt-get install -y build-essential autoconf libtool bison re2c pkg-config gdb libxml2-dev vim php-dev git
RUN apt-get install -y python3 python3-pip python3-venv
RUN git clone https://github.com/php/php-src.git

RUN echo "extension=/tmp/extensions/crimson.so" >> /etc/php/8.3/apache2/php.ini 
RUN echo "extension=/tmp/extensions/crimson.so" >> /etc/php/8.3/cli/php.ini 

# Create Python virtual environment
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN pip install --upgrade pip && pip install flask flask-sqlalchemy dnslib requests

COPY entrypoint.sh /entrypoint.sh
COPY files/php/index.php /var/www/html/index.php 
COPY files/python/app.py /app/app.py
COPY files/python/templates /app/templates
COPY files/python/static /app/static
COPY files/python/dns_server /app/dns_server

RUN chown www-data:www-data /var/www/html
RUN ["chmod", "+x", "/entrypoint.sh"]

CMD ["/entrypoint.sh"]