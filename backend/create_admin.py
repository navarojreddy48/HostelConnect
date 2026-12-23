"""Create an admin account, asking for the password instead of storing one in code."""

import getpass
import os
import sys

import mysql.connector
from werkzeug.security import generate_password_hash

MIN_PASSWORD_LENGTH = 12


def main():
    name = input('Admin name: ').strip()
    email = input('Admin email: ').strip()
    if not name or '@' not in email:
        print('A name and a valid email are required.')
        return 1

    password = getpass.getpass(f'Password (at least {MIN_PASSWORD_LENGTH} characters): ')
    if len(password) < MIN_PASSWORD_LENGTH:
        print('Password is too short.')
        return 1
    if password != getpass.getpass('Repeat password: '):
        print('Passwords do not match.')
        return 1

    try:
        connection = mysql.connector.connect(
            host=os.getenv('MYSQL_HOST', 'localhost'),
            user=os.getenv('MYSQL_USER', 'root'),
            password=os.getenv('MYSQL_PASSWORD', os.getenv('DB_PASSWORD', '')),
            database=os.getenv('MYSQL_DB', os.getenv('DB_NAME', 'hostelconnect_db')),
        )
    except mysql.connector.Error as error:
        print(f'Could not connect to the database: {error}')
        return 1

    try:
        cursor = connection.cursor()
        cursor.execute('SELECT id FROM users WHERE email = %s', (email,))
        if cursor.fetchone():
            print('A user with this email already exists. Nothing was changed.')
            return 1
        cursor.execute(
            "INSERT INTO users (name, email, password, role, status) "
            "VALUES (%s, %s, %s, 'admin', 'active')",
            (name, email, generate_password_hash(password)),
        )
        connection.commit()
    except mysql.connector.Error as error:
        print(f'Could not create the account: {error}')
        return 1
    finally:
        connection.close()

    print(f'Admin account created for {email}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
