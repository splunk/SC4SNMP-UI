import React, {useCallback, useContext, useEffect, useRef} from 'react';
import Button from '@splunk/react-ui/Button';
import Modal from '@splunk/react-ui/Modal';
import Select from '@splunk/react-ui/Select';
import Text from '@splunk/react-ui/Text';
import { createDOMID } from '@splunk/ui-utils/id';
import P from '@splunk/react-ui/Paragraph';
import api from "../../api";
import GroupContext from "../../store/group-contxt";
import validateInventoryAndGroup from "../validation/ValidateInventoryAndGroup";
import InventoryDevicesValidationContxt from "../../store/inventory-devices-validation-contxt";
import { validationMessage } from "../../styles/ValidationStyles";
import { StyledControlGroup, StyledModalBody, StyledModalHeader } from "../../styles/inventory/InventoryStyle";
import ErrorsModalContext from "../../store/errors-modal-contxt";
import ValidationGroup from "../validation/ValidationGroup";


function AddDeviceModal(){
    const GrCtx = useContext(GroupContext);
    const ValCtx = useContext(InventoryDevicesValidationContxt);
    const ErrCtx = useContext(ErrorsModalContext);
    const returnFocusRef = useRef(null);

    // Opened from a per-group "new device" button in GroupsList, so there is no
    // single fixed trigger element to reference.
    useEffect(() => {
        if (GrCtx.addDeviceOpen) {
            returnFocusRef.current = document.activeElement;
        }
    }, [GrCtx.addDeviceOpen]);

    const handleChangeAddress = useCallback((e, { value: val }) => {
        GrCtx.setAddress(val);
    }, [GrCtx]);

    const handleChangePort = useCallback((e, { value: val }) => {
        GrCtx.setPort(val);
    }, [GrCtx]);

    const handleChangeVersion = useCallback((e, { value: val }) => {
        GrCtx.setVersion(val);
        ValCtx.resetErrors('version');
    }, [GrCtx, ValCtx]);

    const handleChangeCommunity = useCallback((e, { value: val }) => {
        GrCtx.setCommunity(val);
    }, [GrCtx]);

    const handleChangeSecret = useCallback((e, { value: val }) => {
        GrCtx.setSecret(val);
    }, [GrCtx]);

    const handleChangeSecurityEngine = useCallback((e, { value: val }) => {
        GrCtx.setSecurityEngine(val);
    }, [GrCtx]);

    const postDevice = useCallback((deviceObj) => {
        api.post("/devices/add", deviceObj)
            .then(() => {
                GrCtx.setEditedGroupId(GrCtx.groupId);
                GrCtx.makeGroupsChange();
        })
        .catch((error) => {
                ErrCtx.setOpen(true);
                ErrCtx.setErrorType("error");
                ErrCtx.setMessage(error.response.data.message);
            })
    }, [GrCtx, ErrCtx]);

    const updateDevice = useCallback((deviceObj, deviceId) => {
        api.post(`/devices/update/${deviceId}`, deviceObj)
            .then(() => {
                GrCtx.setEditedGroupId(GrCtx.groupId);
                GrCtx.makeGroupsChange();
        })
        .catch((error) => {
                ErrCtx.setOpen(true);
                ErrCtx.setErrorType("error");
                ErrCtx.setMessage(error.response.data.message);
            })
    }, [GrCtx, ErrCtx]);

    const handleRequestClose = () => {
        ValCtx.resetAllErrors();
        GrCtx.resetDevice();
        GrCtx.setAddDeviceOpen(false);
    }

    const handleApply = useCallback(() => {
        const deviceObj = {
            address: GrCtx.address,
            port: GrCtx.port,
            version: GrCtx.version,
            community: GrCtx.community,
            secret: GrCtx.secret,
            securityEngine: GrCtx.securityEngine,
            groupId: GrCtx.groupId,
            inGroupConfig: true,
        };
        const validation = validateInventoryAndGroup(deviceObj)
        delete deviceObj.inGroupConfig;

        if (validation[0]){
            // form is valid
            ValCtx.resetAllErrors();
            if (GrCtx.isDeviceEdit){
                updateDevice(deviceObj, GrCtx.deviceId)
            }else{
                postDevice(deviceObj);
            }
            GrCtx.resetDevice();
            GrCtx.setAddDeviceOpen(false);
        }else{
            // form is invalid
            const errors = validation[1];
            Object.keys(errors).forEach((property) => {
                if (errors[property].length > 0){
                    ValCtx.setErrors(property, errors[property]);
                }else{
                    ValCtx.resetErrors(property);
                }
            });
        };
        },
        [GrCtx, ValCtx, postDevice, updateDevice]
    );

    return (
        <div>
            <Modal onRequestClose={handleRequestClose} open={GrCtx.addDeviceOpen} returnFocus={returnFocusRef} style={{ width: '600px' }}>
                <StyledModalHeader title={((GrCtx.isDeviceEdit) ? `Edit device` : `Add a new device to ${GrCtx.groupName}`)} />
                <StyledModalBody>
                    <StyledControlGroup labelWidth={140} label="IP address">
                        <ValidationGroup>
                            <Text data-test='sc4snmp:form:ip-input' value={GrCtx.address} onChange={handleChangeAddress} error={(!!(ValCtx.addressErrors))}/>
                            {((ValCtx.addressErrors) ? ValCtx.addressErrors.map((el) => <P data-test="sc4snmp:ip-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>
                    <StyledControlGroup labelWidth={140} label="Port" help="Leave blank to use the group's port from Inventory.">
                        <ValidationGroup>
                            <Text data-test="sc4snmp:form:port-input" value={GrCtx.port} onChange={handleChangePort} error={(!!(ValCtx.portErrors))}/>
                            {((ValCtx.portErrors) ? ValCtx.portErrors.map((el) => <P data-test="sc4snmp:port-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledControlGroup label="SNMP version" labelWidth={140}>
                        <Select data-test="sc4snmp:form:select-version" defaultValue={GrCtx.version} value={GrCtx.version} onChange={handleChangeVersion}>
                            <Select.Option data-test="sc4snmp:form:version-from-inventory" label="From inventory" value=""/>
                            <Select.Option data-test="sc4snmp:form:version-1" label="1" value="1"/>
                            <Select.Option data-test="sc4snmp:form:version-2c" label="2c" value="2c"/>
                            <Select.Option data-test="sc4snmp:form:version-3" label="3" value="3"/>
                        </Select>
                        {ValCtx.versionErrors?.map((message) => <P key={message} style={validationMessage}>{message}</P>)}
                    </StyledControlGroup>

                    <StyledControlGroup labelWidth={140} label="Community">
                        <ValidationGroup>
                            <Text data-test="sc4snmp:form:community-input" value={GrCtx.community} onChange={handleChangeCommunity} error={(!!(ValCtx.communityErrors))}/>
                            {((ValCtx.communityErrors) ? ValCtx.communityErrors.map((el) => <P data-test="sc4snmp:community-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledControlGroup labelWidth={140} label="Secret">
                        <ValidationGroup>
                            <Text data-test="sc4snmp:form:secret-input" value={GrCtx.secret} onChange={handleChangeSecret} error={(!!(ValCtx.secretErrors))}/>
                            {((ValCtx.secretErrors) ? ValCtx.secretErrors.map((el) => <P data-test="sc4snmp:secret-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledControlGroup labelWidth={140} label="Security Engine">
                        <ValidationGroup>
                            <Text data-test="sc4snmp:form:security-engine-input" value={GrCtx.securityEngine} onChange={handleChangeSecurityEngine} error={(!!(ValCtx.securityEngineErrors))}/>
                            {((ValCtx.securityEngineErrors) ? ValCtx.securityEngineErrors.map((el) => <P data-test="sc4snmp:security-engine-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                </StyledModalBody>
                <Modal.Footer>
                    <Button data-test="sc4snmp:form:cancel-button" appearance="secondary" onClick={handleRequestClose} label="Cancel" />
                    <Button data-test="sc4snmp:form:submit-form-button" appearance="primary" label="Submit" onClick={handleApply} />
                </Modal.Footer>
            </Modal>
        </div>
    );
};

export default AddDeviceModal;
