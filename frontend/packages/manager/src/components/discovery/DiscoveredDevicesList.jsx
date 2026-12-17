import React, { useEffect, useRef, useState } from 'react';
import PropTypes from 'prop-types';
import Button from '@splunk/react-ui/Button';
import Checkbox from '@splunk/react-ui/Checkbox';
import Message from '@splunk/react-ui/Message';
import Paginator from '@splunk/react-ui/Paginator';
import Select from '@splunk/react-ui/Select';
import Table from '@splunk/react-ui/Table';
import api from '../../api';
import { useGroupContext } from '../../store/group-contxt';
import { useInventoryContext } from '../../store/inventory-contxt';
import { useMenuHeaderContxt } from '../../store/menu-header-contxt';
import { StyledFramedTable } from '../../styles/common/ListStyles';
import { ResultsActions, ResultsControls, ResultsToolbar } from '../../styles/discovery/DiscoveryStyle';
import AddDiscoveredDevicesModal from './AddDiscoveredDevicesModal';

const pageSizes = [10, 20, 50, 100];
const lastSeenFormat = new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
});

function DiscoveredDevicesList({ enabled = null }) {
    const [entries, setEntries] = useState([]);
    const [entriesError, setEntriesError] = useState('');
    const [entry, setEntry] = useState('');
    const [hideConfigured, setHideConfigured] = useState(false);
    const [page, setPage] = useState(1);
    const [perPage, setPerPage] = useState(20);
    const [results, setResults] = useState({ rows: [], page: 1, pages: 1 });
    const [resultsRefresh, setResultsRefresh] = useState(0);
    const [loading, setLoading] = useState(true);
    const [resultsError, setResultsError] = useState('');
    const [selectedIds, setSelectedIds] = useState(() => new Set());
    const [importRows, setImportRows] = useState(null);
    const importButtonRef = useRef(null);
    const groups = useGroupContext();
    const inventory = useInventoryContext();
    const menu = useMenuHeaderContxt();

    useEffect(() => {
        let active = true;
        api.get('/discovery/results/entries')
            .then(({ data }) => {
                if (active) {
                    setEntries(data);
                }
            })
            .catch(() => {
                if (active) {
                    setEntriesError('Unable to load discovery entry names.');
                }
            });
        return () => { active = false; };
    }, []);

    useEffect(() => {
        let active = true;
        const config = { params: { entry, hideConfigured } };
        setLoading(true);
        setResultsError('');

        async function loadResults() {
            try {
                const { data: count } = await api.get('/discovery/results/count', config);
                if (!active) {
                    return;
                }
                const pages = Math.max(1, Math.ceil(count / perPage));
                const currentPage = Math.min(page, pages);
                const { data: rows } = await api.get(`/discovery/results/${currentPage}/${perPage}`, config);
                if (active) {
                    setResults({ rows, page: currentPage, pages });
                    setLoading(false);
                }
            } catch (error) {
                if (active) {
                    setResultsError(error.response?.data?.message || 'Unable to load discovered devices.');
                    setLoading(false);
                }
            }
        }

        loadResults();
        return () => { active = false; };
    }, [entry, hideConfigured, page, perPage, resultsRefresh, groups.groupsChange, inventory.inventoryChange]);

    const availableRows = results.rows.filter((row) => !row.configured);
    const selectedRows = availableRows.filter((row) => selectedIds.has(row._id));
    let rowSelection = 'none';
    if (selectedRows.length > 0) {
        rowSelection = selectedRows.length === availableRows.length ? 'all' : 'some';
    }

    const clearSelection = () => setSelectedIds(new Set());
    const toggleRow = (row) => {
        if (!row.configured) {
            setSelectedIds((current) => {
                const next = new Set(current);
                if (next.has(row._id)) {
                    next.delete(row._id);
                } else {
                    next.add(row._id);
                }
                return next;
            });
        }
    };

    const refreshAfterImport = ({ added, skipped }) => {
        if (added > 0) {
            inventory.makeInventoryChange();
            groups.makeGroupsChange();
        } else if (skipped > 0) {
            setResultsRefresh((refresh) => refresh + 1);
        } else {
            return;
        }
        clearSelection();
        setPage(results.page);
    };

    const closeImport = () => {
        setImportRows(null);
        importButtonRef.current?.focus();
    };

    let emptyMessage = 'No discovered devices are saved yet.';
    if (entry) {
        emptyMessage = 'No discovered devices are saved for this entry.';
    } else if (enabled === false) {
        emptyMessage = 'No discovered devices are saved. Discovery is disabled in Helm values.';
    }
    if (hideConfigured) {
        emptyMessage = 'No unconfigured devices match this filter.';
    }

    return (
        <>
            <ResultsToolbar>
                <ResultsControls>
                    <Select
                        data-test="sc4snmp:discovery-results-pagination"
                        appearance="subtle"
                        suffixLabel="devices per page"
                        value={perPage}
                        onChange={(event, { value }) => {
                            setPerPage(value);
                            setPage(1);
                            clearSelection();
                        }}
                    >
                        {pageSizes.map((size) => <Select.Option key={size} label={String(size)} value={size} />)}
                    </Select>
                    <Select
                        data-test="sc4snmp:discovery-results-entry"
                        prefixLabel="Entry"
                        value={entry}
                        filter
                        onChange={(event, { value }) => {
                            setEntry(value);
                            setPage(1);
                            clearSelection();
                        }}
                    >
                        <Select.Option label="All" value="" />
                        {entries.map((name) => <Select.Option key={name} label={name} value={name} />)}
                    </Select>
                    <Checkbox checked={hideConfigured} onChange={(event, { checked }) => {
                        setHideConfigured(checked);
                        setPage(1);
                        clearSelection();
                    }}>
                        Hide devices already in Inventory
                    </Checkbox>
                </ResultsControls>
                <ResultsActions>
                    <Button
                        appearance="primary"
                        label="Add to Inventory"
                        disabled={loading || Boolean(resultsError) || selectedRows.length === 0}
                        elementRef={importButtonRef}
                        onClick={() => setImportRows(selectedRows)}
                    />
                    <Paginator
                        aria-label="Discovered devices pages"
                        current={results.page}
                        totalPages={results.pages}
                        alwaysShowLastPageLink
                        onChange={(event, { page: nextPage }) => {
                            setPage(nextPage);
                            clearSelection();
                        }}
                    />
                </ResultsActions>
            </ResultsToolbar>
            {entriesError && <Message appearance="fill" type="error">{entriesError}</Message>}
            {resultsError && <Message appearance="fill" type="error">{resultsError}</Message>}
            {loading && <div role="status">Loading discovered devices…</div>}
            {!loading && !resultsError && (
                <StyledFramedTable
                    stripeRows
                    resizableFillLayout
                    rowSelection={rowSelection}
                    onRequestToggleAllRows={() => setSelectedIds(new Set(
                        rowSelection === 'all' ? [] : availableRows.map((row) => row._id)
                    ))}
                >
                    <Table.Head>
                        <Table.HeadCell>IP</Table.HeadCell>
                        <Table.HeadCell>Subnet</Table.HeadCell>
                        <Table.HeadCell>Entry</Table.HeadCell>
                        <Table.HeadCell>Port</Table.HeadCell>
                        <Table.HeadCell>Version</Table.HeadCell>
                        <Table.HeadCell>Group</Table.HeadCell>
                        <Table.HeadCell>Inventory</Table.HeadCell>
                        <Table.HeadCell>Secret</Table.HeadCell>
                        <Table.HeadCell>Community</Table.HeadCell>
                        <Table.HeadCell>Last seen</Table.HeadCell>
                    </Table.Head>
                    <Table.Body>
                        {results.rows.length === 0 && (
                            <Table.Row><Table.Cell colSpan={11}>{emptyMessage}</Table.Cell></Table.Row>
                        )}
                        {results.rows.map((row) => (
                            <Table.Row
                                key={row._id}
                                data-test="sc4snmp:discovery-result-row"
                                disabled={row.configured}
                                selected={selectedIds.has(row._id)}
                                onRequestToggle={() => toggleRow(row)}
                                rowScreenReaderText={`${row.ip} port ${row.port} in ${row.key}`}
                            >
                                <Table.Cell>{row.ip}</Table.Cell>
                                <Table.Cell>{row.subnet}</Table.Cell>
                                <Table.Cell>{row.key}</Table.Cell>
                                <Table.Cell>{row.port}</Table.Cell>
                                <Table.Cell>{row.version}</Table.Cell>
                                <Table.Cell>{row.group}</Table.Cell>
                                <Table.Cell>{row.configured ? 'Configured' : 'Available'}</Table.Cell>
                                <Table.Cell>{row.secret}</Table.Cell>
                                <Table.Cell>{row.community}</Table.Cell>
                                <Table.Cell>
                                    {row.lastSeen ? (
                                        <time dateTime={row.lastSeen} title={row.lastSeen}>
                                            {lastSeenFormat.format(new Date(row.lastSeen))}
                                        </time>
                                    ) : null}
                                </Table.Cell>
                            </Table.Row>
                        ))}
                    </Table.Body>
                </StyledFramedTable>
            )}
            {importRows && (
                <AddDiscoveredDevicesModal
                    rows={importRows}
                    returnFocus={importButtonRef}
                    onClose={closeImport}
                    onImportComplete={refreshAfterImport}
                    onGoToInventory={() => menu.setActiveTabId('Inventory')}
                />
            )}
        </>
    );
}

DiscoveredDevicesList.propTypes = { enabled: PropTypes.bool };

export default DiscoveredDevicesList;
