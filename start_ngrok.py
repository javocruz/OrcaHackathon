import os
import time

import certifi
from pyngrok import conf, ngrok


def main() -> None:
    # Ensure Python has a CA bundle available (fixes SSL issues on some macOS setups).
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())

    # ngrok requires an authtoken for stable usage.
    # Set it once per shell session:
    #   export NGROK_AUTHTOKEN="..."
    authtoken = os.environ.get("NGROK_AUTHTOKEN")
    if authtoken:
        conf.get_default().auth_token = authtoken

    provider_tunnel = ngrok.connect(8000, "http")
    consumer_tunnel = ngrok.connect(8001, "http")

    provider_url = provider_tunnel.public_url
    consumer_url = consumer_tunnel.public_url

    print("\nNgrok tunnels are up:\n")
    print(f"Provider (8000): {provider_url}")
    print(f"Consumer (8001): {consumer_url}\n")

    print("Paste these into Orca when it asks for the endpoint:\n")
    print(f"Provider endpoint: {provider_url}/api/v1/send_message")
    print(f"Consumer endpoint: {consumer_url}/api/v1/send_message\n")

    print("Keep this process running. Ctrl+C to stop tunnels.\n")
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        pass
    finally:
        ngrok.kill()


if __name__ == "__main__":
    main()
