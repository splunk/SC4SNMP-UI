import styled from 'styled-components';
import { variables } from '@splunk/themes';
import { Pagination } from '../inventory/InventoryStyle';

export const DiscoveryNotice = styled.div`
    padding: ${variables.spacingLarge} 0;
`;

export const ResultsToolbar = styled(Pagination)`
    flex-wrap: wrap;
    gap: ${variables.spacingSmall};
    margin-top: ${variables.spacingSmall};
`;

export const ResultsControls = styled.div`
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: ${variables.spacingSmall};
    min-width: 0;
`;

export const ResultsActions = styled(ResultsControls)`
    justify-content: flex-end;
    margin-inline-start: auto;
`;

export const DeviceRulesTableContainer = styled.div`
    width: fit-content;
    min-width: 50%;
    max-width: 100%;
`;

const DeviceRulesTable = styled.table`
    width: 100%;
    table-layout: auto;
    border-collapse: collapse;
    color: inherit;
    font: inherit;

    &, thead, tbody, tr, th, td {
        background: transparent;
        border: 0;
    }

    th, td {
        padding: ${variables.spacingXSmall} ${variables.spacingLarge};
        text-align: left;
        vertical-align: top;
        white-space: normal;
        overflow-wrap: anywhere;
    }

    th {
        font-weight: bold;
    }
`;

export default DeviceRulesTable;
