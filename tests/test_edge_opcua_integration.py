import shutil
import socket
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

try:
    from asyncua import Server, ua
    from asyncua.crypto.cert_gen import setup_self_signed_certificate
    from asyncua.crypto.truststore import TrustStore
    from asyncua.crypto.validator import CertificateValidator, CertificateValidatorOptions
    from cryptography.x509.oid import ExtendedKeyUsageOID
except ImportError:  # Installed by the Physical Intelligence CI optional-extra job.
    Server = None
    ua = None


from bari_pi.core import Domain
from bari_pi.edge_opcua import OpcUaNodeMapping, OpcUaReadOnlyCollector
from bari_pi.outbox import DurableObservationOutbox


@unittest.skipIf(Server is None, "install the optional edge-opcua extra")
class OpcUaSecureProtocolIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_signed_encrypted_server_and_namespace_uri_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client_uri = "urn:bari:edge:opcua:ci-client"
            server_uri = "urn:bari:opcua:ci-server"
            namespace_uri = "urn:bari:integration:site01"
            host_name = "localhost"

            server_key = root / "server-key.pem"
            server_cert = root / "server-cert.der"
            client_key = root / "client-key.pem"
            client_cert = root / "client-cert.der"
            await setup_self_signed_certificate(
                server_key,
                server_cert,
                server_uri,
                host_name,
                [ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH],
                {"organizationName": "BARI PI CI"},
            )
            await setup_self_signed_certificate(
                client_key,
                client_cert,
                client_uri,
                socket.gethostname(),
                [ExtendedKeyUsageOID.CLIENT_AUTH],
                {"organizationName": "BARI PI CI"},
            )
            client_key.chmod(0o600)

            trusted_clients = root / "trusted-clients"
            trusted_clients.mkdir()
            shutil.copyfile(client_cert, trusted_clients / client_cert.name)
            trust_store = TrustStore([trusted_clients], [])
            await trust_store.load()

            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]

            server = Server()
            await server.init()
            await server.set_application_uri(server_uri)
            server.set_endpoint(f"opc.tcp://{host_name}:{port}/bari-pi-ci/")
            server.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt])
            server.set_certificate_validator(
                CertificateValidator(
                    options=(
                        CertificateValidatorOptions.TRUSTED_VALIDATION
                        | CertificateValidatorOptions.PEER_CLIENT
                    ),
                    trust_store=trust_store,
                )
            )
            await server.load_certificate(str(server_cert))
            await server.load_private_key(str(server_key))

            namespace_index = await server.register_namespace(namespace_uri)
            cabinet = await server.nodes.objects.add_object(namespace_index, "Cabinet17")
            await cabinet.add_variable_with_id(
                ua.NodeId("Site01/Cabinet17/Temperature", namespace_index),
                ua.QualifiedName("Temperature", namespace_index),
                ua.Variant(42.75, ua.VariantType.Double),
            )
            configured_node_id = f"nsu={namespace_uri};s=Site01/Cabinet17/Temperature"

            outbox_path = root / "outbox.sqlite"
            with DurableObservationOutbox(str(outbox_path)) as outbox:
                collector = OpcUaReadOnlyCollector(
                    endpoint=f"opc.tcp://{host_name}:{port}/bari-pi-ci/",
                    client_certificate=str(client_cert),
                    client_private_key=str(client_key),
                    trusted_server_certificate=str(server_cert),
                    client_application_uri=client_uri,
                    node_mappings=[
                        OpcUaNodeMapping(
                            node_id=configured_node_id,
                            domain=Domain.TELECOM,
                            source_id="CABINET-17",
                            metric="cabinet_temperature",
                            unit="celsius",
                            minimum_value=-20,
                            maximum_value=100,
                            asset_id=str(uuid.uuid4()),
                        )
                    ],
                    outbox=outbox,
                )
                try:
                    await server.start()
                    report = await collector.collect_once()
                    self.assertEqual(report.observations_read, 1, report)
                    self.assertEqual(report.observations_persisted, 1, report)
                    self.assertEqual(report.rejected, 0, report)
                    delivered = []
                    flush = outbox.flush(
                        delivered.append,
                        now=datetime.now(timezone.utc),
                    )
                    self.assertEqual(flush.delivered, 1)
                    self.assertEqual(delivered[0].value, 42.75)
                    self.assertEqual(delivered[0].unit, "celsius")
                    self.assertEqual(delivered[0].asset_id, collector.node_mappings[0].asset_id)
                    self.assertEqual(delivered[0].source_id, "CABINET-17")
                finally:
                    await server.stop()


if __name__ == "__main__":
    unittest.main()
