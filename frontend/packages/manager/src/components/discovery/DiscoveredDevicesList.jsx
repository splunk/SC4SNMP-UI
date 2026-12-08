import React, { useEffect, useState } from 'react';
import PropTypes from 'prop-types';
import Message from '@splunk/react-ui/Message';
import Paginator from '@splunk/react-ui/Paginator';
import Select from '@splunk/react-ui/Select';
import Table from '@splunk/react-ui/Table';
import api from '../../api';
import { StyledFramedTable } from '../../styles/common/ListStyles';
import { ResultsControls, ResultsToolbar } from '../../styles/discovery/DiscoveryStyle';

const pageSizes = [10, 20, 50, 100];
const lastSeenFormat = new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
});

function DiscoveredDevicesList({ enabled = null }) {
    const [entries, setEntries] = useState([]);
    const [entriesError, setEntriesError] = useState('');
    const [entry, setEntry] = useState('');
    const [page, setPage] = useState(1);
    const [perPage, setPerPage] = useState(20);
    const [results, setResults] = useState({ rows: [], page: 1, pages: 1 });
    const [loading, setLoading] = useState(true);
    const [resultsError, setResultsError] = useState('');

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
        const config = { params: { entry } };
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
    }, [entry, page, perPage]);

    let emptyMessage = 'No discovered devices are saved yet.';
    if (entry) {
        emptyMessage = 'No discovered devices are saved for this entry.';
    } else if (enabled === false) {
        emptyMessage = 'No discovered devices are saved. Discovery is disabled in Helm values.';
    }

    return (
        <>
            <ResultsToolbar>
                <ResultsControls>
                    <Select
                        data-test="sc4snmp:discovery-results-entry"
                        prefixLabel="Entry"
                        value={entry}
                        filter
                        onChange={(event, { value }) => {
                            setEntry(value);
                            setPage(1);
                        }}
                    >
                        <Select.Option label="All" value="" />
                        {entries.map((name) => <Select.Option key={name} label={name} value={name} />)}
                    </Select>
                    <Select
                        data-test="sc4snmp:discovery-results-pagination"
                        appearance="subtle"
                        suffixLabel="devices per page"
                        value={perPage}
                        onChange={(event, { value }) => {
                            setPerPage(value);
                            setPage(1);
                        }}
                    >
                        {pageSizes.map((size) => <Select.Option key={size} label={String(size)} value={size} />)}
                    </Select>
                </ResultsControls>
                <Paginator
                    aria-label="Discovered devices pages"
                    current={results.page}
                    totalPages={results.pages}
                    alwaysShowLastPageLink
                    onChange={(event, { page: nextPage }) => setPage(nextPage)}
                />
            </ResultsToolbar>
            {entriesError && <Message appearance="fill" type="error">{entriesError}</Message>}
            {resultsError && <Message appearance="fill" type="error">{resultsError}</Message>}
            {loading && <div role="status">Loading discovered devices…</div>}
            {!loading && !resultsError && (
                <StyledFramedTable stripeRows resizableFillLayout>
                    <Table.Head>
                        <Table.HeadCell>IP</Table.HeadCell>
                        <Table.HeadCell>Subnet</Table.HeadCell>
                        <Table.HeadCell>Entry</Table.HeadCell>
                        <Table.HeadCell>Port</Table.HeadCell>
                        <Table.HeadCell>Version</Table.HeadCell>
                        <Table.HeadCell>Group</Table.HeadCell>
                        <Table.HeadCell>Secret</Table.HeadCell>
                        <Table.HeadCell>Community</Table.HeadCell>
                        <Table.HeadCell>Last seen</Table.HeadCell>
                    </Table.Head>
                    <Table.Body>
                        {results.rows.length === 0 && (
                            <Table.Row><Table.Cell colSpan={9}>{emptyMessage}</Table.Cell></Table.Row>
                        )}
                        {results.rows.map((row) => (
                            <Table.Row key={row._id} data-test="sc4snmp:discovery-result-row">
                                <Table.Cell>{row.ip}</Table.Cell>
                                <Table.Cell>{row.subnet}</Table.Cell>
                                <Table.Cell>{row.key}</Table.Cell>
                                <Table.Cell>{row.port}</Table.Cell>
                                <Table.Cell>{row.version}</Table.Cell>
                                <Table.Cell>{row.group}</Table.Cell>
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
        </>
    );
}

DiscoveredDevicesList.propTypes = { enabled: PropTypes.bool };

export default DiscoveredDevicesList;
