import styled from "styled-components";
import ControlGroup from '@splunk/react-ui/ControlGroup';
import Modal from '@splunk/react-ui/Modal';
import { mixins, variables } from '@splunk/themes';


const Pagination = styled.div`
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 10px;

    & > button {
        flex-grow: 0;
    }
`;


const StyledModalHeader = styled(Modal.Header)`
    padding-top: 20px;
    padding-bottom: 20px;
    & > div > div {
        font-family: 'Proxima Nova Sbold';
        font-weight: 600;
        font-size: 20px;
        line-height: 22px;
    }
`;


const StyledModalBody = styled(Modal.Body)`
     padding-left: 24px;
     padding-right: 24px;

     & > div > div > div > p {
        margin: 0;
     }
`;

const StyledControlGroup = styled(ControlGroup)`
    min-height: 32px;
    margin-bottom: 12px;
    margin-left: 0;
    margin-rifht: 0;
    width: 100%;
    font-style: normal;
    font-weight: 400;
    font-size: 14px;
    line-height: 20px;
`;

const StyledFormSection = styled.div`
    display: flex;
    flex-direction: column;
    gap: ${variables.spacingXSmall};
    width: 100%;
    max-width: 600px;
    min-inline-size: 0;
    margin: 0 0 12px;
    padding: 0;
    border: 0;

    & > span,
    & > legend {
        ${mixins.typography('body', { color: 'active' })};
        display: flex;
        align-items: center;
        min-height: 24px;
        padding: 0;
    }

    & > legend {
        margin-bottom: ${variables.spacingXSmall};
    }
`;

export { Pagination, StyledControlGroup, StyledFormSection, StyledModalBody, StyledModalHeader };
