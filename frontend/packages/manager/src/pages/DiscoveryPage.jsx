import React, { useEffect, useState } from 'react';
import Message from '@splunk/react-ui/Message';
import TabLayout from '@splunk/react-ui/TabLayout';
import api from '../api';
import DiscoveryList from '../components/discovery/DiscoveryList';
import AddDiscoveryModal from '../components/discovery/AddDiscoveryModal';
import DiscoveredDevicesList from '../components/discovery/DiscoveredDevicesList';
import { useDiscoveryContext } from '../store/discovery-contxt';
import { DiscoveryNotice } from '../styles/discovery/DiscoveryStyle';

export default function DiscoveryPage() {
    const [status, setStatus] = useState({});
    const { enabled = null, scanWarningAddressCount } = status;
    const { activeView, setActiveView } = useDiscoveryContext();

    useEffect(() => {
        let active = true;
        api.get('/discovery/status')
            .then((response) => { if (active) { setStatus(response.data || {}); } })
            .catch(() => {});
        return () => { active = false; };
    }, []);

    return (
        <TabLayout
            activePanelId={activeView}
            onChange={(event, { activePanelId }) => setActiveView(activePanelId)}
            inset={false}
        >
            <TabLayout.Panel label="Discovery entries" panelId="entries">
                {enabled === false && (
                    <Message appearance="fill" type="warning" data-test="sc4snmp:discovery:disabled-banner">
                        Discovery is disabled in Helm values (discovery.enabled). Entries can be edited but will not be
                        applied until it is enabled.
                    </Message>
                )}
                <DiscoveryNotice>
                    <Message appearance="fill" type="info" data-test="sc4snmp:discovery:info">
                        Once Discovery is managed in this UI, changes to discovery.autodiscovery in the Helm values or
                        ConfigMap are ignored (use Restore to load them from the section files). After Apply updates
                        an existing entry, its changes take effect at the next scheduled run.
                    </Message>
                </DiscoveryNotice>
                <AddDiscoveryModal scanWarningAddressCount={scanWarningAddressCount} />
                <DiscoveryList />
            </TabLayout.Panel>
            <TabLayout.Panel label="Discovered devices" panelId="results">
                <DiscoveredDevicesList enabled={enabled} />
            </TabLayout.Panel>
        </TabLayout>
    );
}
