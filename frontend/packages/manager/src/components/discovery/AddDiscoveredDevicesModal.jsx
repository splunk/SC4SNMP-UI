import React, { useEffect, useRef, useState } from 'react';
import PropTypes from 'prop-types';
import Button from '@splunk/react-ui/Button';
import Checkbox from '@splunk/react-ui/Checkbox';
import Message from '@splunk/react-ui/Message';
import Modal from '@splunk/react-ui/Modal';
import Multiselect from '@splunk/react-ui/Multiselect';
import NumberInput from '@splunk/react-ui/Number';
import P from '@splunk/react-ui/Paragraph';
import RadioBar from '@splunk/react-ui/RadioBar';
import Table from '@splunk/react-ui/Table';
import { createDOMID } from '@splunk/ui-utils/id';
import api from '../../api';
import { StyledFramedTable } from '../../styles/common/ListStyles';
import { StyledControlGroup, StyledFormSection, StyledModalBody } from '../../styles/inventory/InventoryStyle';
import validateInventoryAndGroup from '../validation/ValidateInventoryAndGroup';

const defaultPolling = {
    walkInterval: 1800,
    maxOidToProcess: '',
    profiles: [],
    smartProfiles: false,
};

function AddDiscoveredDevicesModal({ rows, returnFocus, onClose, onAdded, onGoToInventory }) {
    const hasActiveGroup = rows.some((row) => row.matchedGroupActive);
    const [mode, setMode] = useState(hasActiveGroup ? 'matchedGroup' : 'host');
    const [destinationLabelId] = useState(() => createDOMID('discovery-inventory-destination'));
    const [polling, setPolling] = useState(defaultPolling);
    const [profileNames, setProfileNames] = useState([]);
    const [profilesError, setProfilesError] = useState(false);
    const [saving, setSaving] = useState(false);
    const [errors, setErrors] = useState({});
    const [saveError, setSaveError] = useState('');
    const [outcome, setOutcome] = useState(null);
    const submitting = useRef(false);
    const preview = rows.map((row) => ({
        row,
        destination: mode === 'matchedGroup' && row.matchedGroupActive ? 'matchedGroup' : 'host',
    }));
    const hasHosts = preview.some(({ destination }) => destination === 'host');

    useEffect(() => {
        let active = true;
        api.get('/profiles/names').then(({ data }) => {
            if (active) {
                setProfileNames(data);
            }
        }).catch(() => {
            if (active) {
                setProfilesError(true);
            }
        });
        return () => { active = false; };
    }, []);

    const setField = (field, value) => {
        setPolling((current) => ({ ...current, [field]: value }));
        setErrors((current) => ({ ...current, [field]: [] }));
    };

    const close = () => {
        if (!submitting.current) {
            onClose();
        }
    };

    const submit = async () => {
        if (submitting.current) {
            return;
        }
        setSaveError('');
        if (hasHosts) {
            const [valid, fieldErrors] = validateInventoryAndGroup({ ...polling, initProfiles: profileNames });
            setErrors(fieldErrors);
            if (!valid) {
                return;
            }
        }
        submitting.current = true;
        setSaving(true);
        try {
            const { data } = await api.post('/discovery/results/add-to-inventory', {
                targets: preview.map(({ row, destination }) => ({ resultId: row._id, destination })),
                polling: hasHosts ? polling : defaultPolling,
            });
            setOutcome(data);
            if (data.added > 0) {
                onAdded();
            }
        } catch (error) {
            setSaveError(error.response?.data?.message || 'Unable to add the selected devices to Inventory.');
        } finally {
            submitting.current = false;
            setSaving(false);
        }
    };

    const fieldError = (field) => errors[field]?.length ? errors[field].join(' ') : undefined;

    return (
        <Modal open onRequestClose={close} returnFocus={returnFocus} style={{ width: '780px' }}>
            <Modal.Header title="Add discovered devices to Inventory" />
            <StyledModalBody>
                {outcome ? (
                    <>
                        <P>{outcome.added} added, {outcome.skipped} skipped, {outcome.failed} failed.</P>
                        {outcome.added > 0 && <P>Open Inventory and select Apply changes to start polling the added devices.</P>}
                        <StyledFramedTable stripeRows>
                            <Table.Head>
                                <Table.HeadCell>IP</Table.HeadCell>
                                <Table.HeadCell>Port</Table.HeadCell>
                                <Table.HeadCell>Entry</Table.HeadCell>
                                <Table.HeadCell>Status</Table.HeadCell>
                                <Table.HeadCell>Details</Table.HeadCell>
                            </Table.Head>
                            <Table.Body>
                                {outcome.results.map((row) => {
                                    const selected = rows.find((device) => device._id === row.resultId);
                                    return (
                                        <Table.Row key={row.resultId}>
                                            <Table.Cell>{row.address ?? selected?.ip}</Table.Cell>
                                            <Table.Cell>{row.port ?? selected?.port}</Table.Cell>
                                            <Table.Cell>{selected?.key}</Table.Cell>
                                            <Table.Cell>{row.status}</Table.Cell>
                                            <Table.Cell>{row.message}</Table.Cell>
                                        </Table.Row>
                                    );
                                })}
                            </Table.Body>
                        </StyledFramedTable>
                    </>
                ) : (
                    <>
                        <StyledFormSection>
                            <span id={destinationLabelId}>Inventory destination</span>
                            <RadioBar labelledBy={destinationLabelId} disabled={saving} value={mode} onChange={(event, { value }) => setMode(value)}>
                                <RadioBar.Option value="host" label="Add as individual hosts" />
                                <RadioBar.Option value="matchedGroup" label="Use matched groups where active" disabled={!hasActiveGroup} />
                            </RadioBar>
                        </StyledFormSection>
                        {mode === 'matchedGroup' && hasHosts && (
                            <P>Devices without an active matched group are added as individual hosts.</P>
                        )}
                        <StyledFramedTable stripeRows>
                            <Table.Head>
                                <Table.HeadCell>IP</Table.HeadCell>
                                <Table.HeadCell>Port</Table.HeadCell>
                                <Table.HeadCell>Entry</Table.HeadCell>
                                <Table.HeadCell>Matched group</Table.HeadCell>
                                <Table.HeadCell>Add as</Table.HeadCell>
                            </Table.Head>
                            <Table.Body>
                                {preview.map(({ row, destination }) => (
                                    <Table.Row key={row._id}>
                                        <Table.Cell>{row.ip}</Table.Cell>
                                        <Table.Cell>{row.port}</Table.Cell>
                                        <Table.Cell>{row.key}</Table.Cell>
                                        <Table.Cell>{row.group}</Table.Cell>
                                        <Table.Cell>{destination === 'matchedGroup' ? `Group ${row.group}` : 'Individual host'}</Table.Cell>
                                    </Table.Row>
                                ))}
                            </Table.Body>
                        </StyledFramedTable>
                        {rows.some((row) => row.version === '3') && (
                            <P>List the selected SNMPv3 Secrets in <code>poller.usernameSecrets</code> so the poller can mount them. Inventory discovers the security engine during polling.</P>
                        )}
                        {rows.some((row) => typeof row.ip === 'string' && row.ip.includes(':')) && (
                            <P>Set <code>poller.ipv6Enabled</code> to true in Helm values to poll IPv6 devices.</P>
                        )}
                        {hasHosts ? (
                            <>
                                <P>These polling settings apply to individual hosts. Group members use the group’s settings.</P>
                                <StyledControlGroup label="Walk Interval (s)" error={fieldError('walkInterval')}>
                                    <NumberInput disabled={saving} value={polling.walkInterval} onChange={(event, { value }) => setField('walkInterval', value)} />
                                </StyledControlGroup>
                                <StyledControlGroup label="Max OID to process" error={fieldError('maxOidToProcess')}>
                                    <NumberInput disabled={saving} value={polling.maxOidToProcess === '' ? undefined : polling.maxOidToProcess} onChange={(event, { value }) => setField('maxOidToProcess', value ?? '')} />
                                </StyledControlGroup>
                                <StyledControlGroup label="Profiles" error={fieldError('profiles')}>
                                    <Multiselect disabled={saving} values={polling.profiles} onChange={(event, { values }) => setField('profiles', values)}>
                                        {profileNames.map((name) => <Multiselect.Option key={name} label={name} value={name} />)}
                                    </Multiselect>
                                </StyledControlGroup>
                                <Checkbox checked={polling.smartProfiles} disabled={saving} onChange={(event, { checked }) => setField('smartProfiles', checked)}>
                                    Smart Profiles enabled
                                </Checkbox>
                                {profilesError && <Message type="warning">Unable to load profile names.</Message>}
                            </>
                        ) : <P>Group members use the group’s polling settings.</P>}
                        {saveError && <Message type="error">{saveError}</Message>}
                    </>
                )}
            </StyledModalBody>
            <Modal.Footer>
                <Button label={outcome ? 'Close' : 'Cancel'} disabled={saving} onClick={close} />
                {outcome ? (
                    outcome.added > 0 && <Button appearance="primary" label="Go to Inventory" onClick={onGoToInventory} />
                ) : (
                    <Button appearance="primary" label="Add devices" disabled={saving} onClick={submit} />
                )}
            </Modal.Footer>
        </Modal>
    );
}

AddDiscoveredDevicesModal.propTypes = {
    rows: PropTypes.arrayOf(PropTypes.shape({
        _id: PropTypes.string.isRequired,
        ip: PropTypes.string.isRequired,
        port: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
        key: PropTypes.string,
        group: PropTypes.string,
        version: PropTypes.string,
        matchedGroupActive: PropTypes.bool,
    })).isRequired,
    returnFocus: PropTypes.shape({ current: PropTypes.object }).isRequired,
    onClose: PropTypes.func.isRequired,
    onAdded: PropTypes.func.isRequired,
    onGoToInventory: PropTypes.func.isRequired,
};

export default AddDiscoveredDevicesModal;
